"""Desktop text routes. Never infer a free account from an API key."""
import json
from types import SimpleNamespace
import httpx
from auto_upload.content.model_pool import (GEMMA_4_31B, InvalidModelOutput, google_config, google_json,
                                            google_model, model_order)

URL = {"groq":"https://api.groq.com/openai/v1/chat/completions",
       "openrouter":"https://openrouter.ai/api/v1/chat/completions"}
KEY = {"gemini":"GEMINI_API_KEY","groq":"GROQ_API_KEY","openrouter":"OPENROUTER_API_KEY"}
QWEN_GROQ = "qwen/qwen3.8-27b"
MODELS = ("openai/gpt-oss-120b","openai/gpt-oss-20b",QWEN_GROQ)


FREE_MODELS = ("google/gemma-4-31b-it:free","z-ai/glm-5.3:free","openrouter/free")


def settings(profile):
    cfg=dict(provider="gemini",groq=MODELS[0],openrouter=FREE_MODELS[0],
                free=False,groq_free=False,backup=True,cross=False) | profile.get("ai",{})
    if cfg["groq_free"]:
        cfg.update(provider="groq",free=True,backup=True,cross=False)
    return cfg


def free_provider(profile):
    cfg=settings(profile)
    return "groq" if cfg["groq_free"] else "openrouter" if cfg["free"] else ""


def allowed(provider,free):
    # True was the original OpenRouter-only flag.
    return not free or provider==("openrouter" if free is True else free)


def order(profile,available):
    cfg=settings(profile)
    primary=free_provider(profile) or cfg["provider"]
    providers=[primary]
    if cfg["backup"] and cfg["cross"] and not cfg["free"]:
        providers.extend(p for p in ("groq","openrouter","gemini") if p!=primary and p in available)
    result=[]
    for p in providers:
        if p=="gemini":
            names=model_order(profile["model"],profile["fallback"])
            if not names or any(not google_model(m) for m in names):
                raise ValueError("Kiểm tra tên model Gemini hoặc Gemma.")
        else:
            options=FREE_MODELS if p=="openrouter" else MODELS
            if cfg[p] not in options:raise ValueError("Model không được hỗ trợ.")
            names=[p+":"+m for m in dict.fromkeys([cfg[p],*options])]
        result.extend(names if cfg["backup"] else names[:1])
    return result


class AIError(Exception):
    def __init__(self,code,message,retry_seconds=0):
        self.retry_seconds=retry_seconds
        self.code=code
        self.message=message
        super().__init__(message)


async def complete(route,key,parts,prompt,schema,limit,free,transport=None,emit=None):
    provider,_,name=route.partition(":")
    if provider not in URL or name not in (FREE_MODELS if provider=="openrouter" else MODELS):
        raise ValueError("Model API không hợp lệ.")
    if not allowed(provider,free):raise ValueError("Chỉ miễn phí · đã chặn model.")
    if not key:raise ValueError("Thiếu khóa "+provider)
    data=[p if isinstance(p,str) else getattr(p,"text",None) for p in parts]
    text="\n".join(filter(None,data))
    if not text:raise ValueError("Cần dữ liệu văn bản để viết bài.")
    payload=dict(model=name,messages=[
        dict(role="system",content=prompt+"\nReturn only one JSON object matching this schema:\n"+
             json.dumps(schema,ensure_ascii=False,separators=(",",":"))),
        dict(role="user",content=text)],response_format={"type":"json_object"},
        max_tokens=min(limit,5200))
    if provider=="openrouter":
        payload["provider"]={"max_price":{"prompt":0,"completion":0,"request":0}}
    elif name==QWEN_GROQ:
        # Use Qwen's instruction mode for catalogue prose and JSON edits.
        payload["reasoning_effort"]="none"
    else:
        payload.update(reasoning_effort="low",reasoning_format="hidden")
    async with httpx.AsyncClient(timeout=45,transport=transport,follow_redirects=False) as http:
        headers={"Authorization":"Bearer "+key}
        if emit:
            payload["stream"]=True
            if provider=="openrouter":payload["stream_options"]={"include_usage":True}
            async with http.stream("POST",URL[provider],headers=headers,json=payload) as r:
                if r.is_success and "text/event-stream" in r.headers.get("content-type",""):
                    body=await read_events(r,emit)
                else:
                    await r.aread()
                    body=None
            if r.status_code in (400,422) and "stream" in r.text.lower():
                payload.pop("stream")
                payload.pop("stream_options",None)
                r=await http.post(URL[provider],headers=headers,json=payload)
        else:
            r=await http.post(URL[provider],headers=headers,json=payload)
            body=None
    from auto_upload.quota import observe
    if body is None:
        try:body=r.json()
        except ValueError:body={}
    error=body.get("error") if isinstance(body,dict) else None
    code=r.status_code
    if r.is_success and error:
        try:code=int(error["code"])
        except (KeyError,TypeError,ValueError):code=502
    reason,wait=observe(route,key,r,code,error)
    if not r.is_success or error:
        if provider=="groq" and code==400 and isinstance(error,dict):
            if error.get("code")=="json_validate_failed":
                raise InvalidModelOutput("Groq · HTTP 400 · Model trả JSON không hợp lệ.")
            reason="Yêu cầu bị từ chối. Kiểm tra tham số và độ dài dữ liệu."
        raise AIError(code,f"{route} · HTTP {code} · {reason}".rstrip(" ·"),wait)
    try:
        choice=body["choices"][0]
        raw=choice["message"]["content"]
        usage=body.get("usage") or {}
        tokens=usage.get("completion_tokens") or 0
        thinking=min(tokens,(usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)
        if not raw or choice.get("finish_reason")=="length":
            raise ValueError()
    except (KeyError,ValueError,TypeError,IndexError):
        error=InvalidModelOutput(provider+" · Phản hồi trống hoặc bị cắt do giới hạn đầu ra.")
        if isinstance(body,dict) and isinstance(body.get("usage"),dict):
            error.usage=body["usage"]
        raise error from None
    return SimpleNamespace(text=raw,model_version=body.get("model") or route,usage_metadata=SimpleNamespace(
        prompt_token_count=usage.get("prompt_tokens",0),candidates_token_count=tokens-thinking,
        thoughts_token_count=thinking,total_token_count=usage.get("total_tokens",0)))


async def read_events(response,emit):
    text=[]
    usage={}
    model=finish=None
    async for line in response.aiter_lines():
        if not line.startswith("data:"):continue
        data=line[5:].strip()
        if data=="[DONE]":break
        if not data:continue
        event=json.loads(data)
        if event.get("error"):return event
        model=event.get("model") or model
        usage=event.get("usage") or (event.get("x_groq") or {}).get("usage") or usage
        for choice in event.get("choices") or []:
            fragment=(choice.get("delta") or {}).get("content")
            if fragment:
                text.append(fragment)
                emit(fragment)
            finish=choice.get("finish_reason") or finish
    if finish!="stop":raise InvalidModelOutput("Luồng AI kết thúc chưa đầy đủ.")
    return dict(model=model,usage=usage,choices=[dict(message=dict(content="".join(text)),finish_reason=finish)])


class Writer:
    def __init__(self,primary,fallback):
        from auto_upload import channels,automation
        self.free=free_provider(channels.active or {})
        self.routes=model_order(primary,fallback)
        self.keys={}
        self.gemini=None
        for route in self.routes:
            provider=route.partition(":")[0] if ":" in route else "gemini"
            if not allowed(provider,self.free):raise ValueError("Model bị chặn trong chế độ miễn phí.")
            if provider not in self.keys:
                self.keys[provider]=automation.secret(provider,KEY[provider])
        if "gemini" in self.keys:
            from google import genai
            from google.genai import types
            opts=types.HttpOptions(timeout=45000,retry_options=types.HttpRetryOptions(attempts=1))
            self.gemini=genai.Client(api_key=self.keys["gemini"],http_options=opts)

    async def collect(self,route,parts,config,stream,emit=None):
        if route not in self.routes:raise ValueError("Model ngoài cấu hình.")
        if ":" in route:
            return [await complete(route,self.keys[route.partition(":")[0]],parts,
                config.system_instruction,config.response_json_schema,config.max_output_tokens,self.free,emit=emit)]
        kwargs=dict(model=route,contents=parts,config=config)
        if not stream:return [await self.gemini.aio.models.generate_content(**kwargs)]
        chunks=[]
        async for chunk in await self.gemini.aio.models.generate_content_stream(**kwargs):
            chunks.append(chunk)
            if emit and chunk.text:emit(chunk.text)
        return chunks

    async def aclose(self):
        if self.gemini:await self.gemini.aio.aclose()

    def close(self):
        if self.gemini:self.gemini.close()


def saved_key(provider):
    import os
    from auto_upload import automation as a,channels
    profile=channels.active or {}
    name=KEY[provider]
    if profile.get("id"):
        return a.vault.get_password(a.SERVICE,channels.credential_id(profile,name)) or ""
    return (a.vault.get_password(a.SERVICE,"desktop-default:"+name) or os.getenv(name)
            or a.vault.get_password(a.SERVICE,provider) or "")


def probe_ai(route,key,free):
    import asyncio
    schema={"type":"object","properties":{"ok":{"type":"boolean"}},"required":["ok"]}
    if ":" in route:
        answer=asyncio.run(complete(route,key,["Return JSON with ok true."],"Connection test",schema,512,free))
        if json.loads(answer.text).get("ok") is not True:raise ValueError()
        total=answer.usage_metadata.total_token_count
    else:
        if free:raise ValueError()
        from google import genai
        from google.genai import types
        opts=types.HttpOptions(timeout=20000,retry_options=types.HttpRetryOptions(attempts=1))
        with genai.Client(api_key=key,http_options=opts) as client:
            if route==GEMMA_4_31B:
                config=google_config(route,types.GenerateContentConfig(max_output_tokens=128,
                                    system_instruction="Connection test",response_json_schema=schema))
                result=client.models.generate_content(model=route,contents="Return JSON with ok true.",config=config)
                if json.loads(google_json(route,result.text or "")).get("ok") is not True:raise ValueError()
            else:
                result=client.models.generate_content(model=route,contents="Reply only OK.")
            if not result.text:raise ValueError()
            total=getattr(result.usage_metadata,"total_token_count",0)
    return f"Đã kết nối · {route} · {total} token"
