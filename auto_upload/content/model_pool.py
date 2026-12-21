"""Ordered Gemini failover with cooldown shared within a single run."""
import json
import os
import re
import time
from threading import Lock

import httpx


GEMMA_4_31B = "gemma-4-31b-it"


def google_model(name):
    return name == GEMMA_4_31B or bool(re.fullmatch(r"gemini-[\w.\-]+",name))


def google_config(name,config):
    if name != GEMMA_4_31B:
        return config
    from google.genai import types
    update = {"thinking_config":types.ThinkingConfig(thinking_level="MINIMAL")}
    if config.response_json_schema is not None:
        # Keep validating the same schema locally on Gemma's text output.
        schema = json.dumps(config.response_json_schema,ensure_ascii=False,separators=(",",":"))
        update.update(system_instruction=(config.system_instruction or "")+
                      "\nReturn only valid JSON matching this schema, without Markdown:\n"+schema,
                      response_mime_type=None,response_json_schema=None)
    return config.model_copy(update=update)


def google_json(name,text):
    if name == GEMMA_4_31B:
        fenced = re.fullmatch(r"\s*```(?:json)?\s*(.*?)\s*```\s*",text,re.I|re.S)
        if fenced:
            return fenced[1]
    return text


def default_fallbacks():
    return os.getenv("GEMINI_FALLBACK_MODELS",os.getenv("GEMINI_FALLBACK_MODEL",""))


def model_order(primary, fallback):
    names=[primary,*(fallback or "").split(",")]
    return tuple(dict.fromkeys(s.strip().removeprefix("models/") for s in names if s.strip()))


class InvalidModelOutput(ValueError):
    """The request finished but did not contain a usable structured response."""


def transient(exc):
    code=getattr(exc,"code",None)
    if code==429:
        info=(str(getattr(exc,"details",""))+" "+str(getattr(exc,"message",""))).lower()
        return "model" in info and "perprojectonly" not in info
    return code in (500,502,503,504) or isinstance(exc,(httpx.TransportError,TimeoutError,InvalidModelOutput))


class ModelPool:
    def __init__(self):
        self.until={}
        self.lock=Lock()

    def wait_seconds(self,primary,fallback):
        with self.lock:
            earliest=min(self.until.get(name,0) for name in model_order(primary,fallback))
        return max(0,earliest-time.monotonic())

    def run(self,primary,fallback,call,notify=None):
        order=model_order(primary,fallback)
        if not order:
            raise ValueError("Thiếu model Gemini")
        if len(order)==1:
            return call(order[0]),order[0]
        last=None
        for model in order:
            with self.lock:
                if self.until.get(model,0)>time.monotonic():
                    continue
            if model!=order[0]:
                if notify:notify("Dự phòng",model)
                else:print("AI fallback",model,flush=True)
            try:
                return call(model),model
            except Exception as exc:
                code=getattr(exc,"code",None)
                quota=code==429 and any(":" in x for x in order)
                unavailable=code==404
                if not (transient(exc) or quota or unavailable):
                    raise
                last=exc
                code=getattr(exc,"code",None)
                seconds=(getattr(exc,"retry_seconds",0) or 300) if code==429 else 90
                if isinstance(exc,InvalidModelOutput):seconds=30
                with self.lock:
                    self.until[model]=time.monotonic()+seconds
                if notify:notify("Tạm nghỉ",f"{model} · {code or 'timeout'} · {seconds}s")
        if last is not None:
            raise last
        raise ValueError("Các model AI đang tạm nghỉ. Thử lại sau.")
