"""One monotonic budget per SKU, shared by draft and repair passes."""
import asyncio
import time

from auto_upload.content.gemini_content import Rate
from auto_upload.token_prices import zero_price


class BudgetExpired(Exception):
    def __init__(self):
        super().__init__("Đã hết ngân sách 120 giây của bài")


class SkipArticle(asyncio.CancelledError):
    """Explicit user cancellation, never caught by model retries."""


class BatchRate(Rate):
    limit=120.0
    reserve=1.5

    def __init__(self,rpm=10):
        super().__init__(rpm)
        self.loop=asyncio.new_event_loop()
        self.cancelled=None
        self.preview=None
        self.token_cap=self.cost_cap=0
        self.prices={}
        self.begin()

    def checkpoint(self):
        if self.cancelled and self.cancelled():raise SkipArticle()

    def begin(self,spent=0):
        self.tokens=self.cost=0
        self.started=time.monotonic()-max(0,spent)

    def allowance(self,model,parts,config):
        if not (self.token_cap or self.cost_cap):return
        prompt=str(config.system_instruction)+str(config.response_json_schema)+"".join(
            p if isinstance(p,str) else str(getattr(p,"text","")) for p in parts)
        estimate=max(1,len(prompt.encode("utf8"))//3)
        limit=config.max_output_tokens
        if self.token_cap:limit=min(limit,self.token_cap-self.tokens-estimate)
        if self.cost_cap and not zero_price(model):
            incoming,outgoing=self.prices.get(model,(0,0))
            if min(incoming,outgoing)<=0:raise ValueError(f"{model} · Nhập đơn giá USD vào/ra trong Báo cáo → Chất lượng và chi phí AI.")
            limit=min(limit,int(((self.cost_cap-self.cost)*1e6-incoming*estimate)/outgoing))
        if limit<128:raise ValueError("Đã chạm giới hạn token hoặc chi phí của bài.")
        config.max_output_tokens=int(limit)

    def account(self,model,chunks):
        usage=next((c.usage_metadata for c in reversed(chunks) if getattr(c,"usage_metadata",None)),None)
        if usage and usage.total_token_count:
            n=usage.total_token_count
            incoming=usage.prompt_token_count or 0
            a,b=self.prices.get(model,(0,0))
            self.tokens+=n
            self.cost+=(a*incoming+b*max(0,n-incoming))/1e6
        elif self.token_cap or self.cost_cap:
            self.tokens=self.token_cap
            self.cost=self.cost_cap

    def spent(self):
        return time.monotonic()-self.started

    def remaining(self):
        self.checkpoint()
        remaining=self.limit-self.reserve-self.spent()
        if remaining<0.1:
            raise BudgetExpired()
        return remaining

    def sleep(self,delay):
        if delay>=self.remaining():
            raise BudgetExpired()
        end=time.monotonic()+delay
        while delay>0:
            time.sleep(min(delay,.15))
            self.checkpoint()
            delay=end-time.monotonic()

    def wait(self):
        self.sleep(max(0,self.next-time.monotonic()))
        self.next=time.monotonic()+self.seconds

    def request(self,client,model,parts,config,stage,stream):
        self.allowance(model,parts,config)
        seconds=min({"template":15,"patch":20,"supplement":20,"verify":20}.get(stage,45),self.remaining())
        from auto_upload.ai_routes import Writer
        live=self.preview if stage=="fast" else None
        pieces=[]
        last=0
        def emit(fragment):
            nonlocal last
            pieces.append(fragment)
            if time.monotonic()-last>=.25:
                live("".join(pieces))
                last=time.monotonic()
        async def collect():
            if isinstance(client,Writer):
                return await client.collect(model,parts,config,stream,emit if live else None)
            kwargs=dict(model=model,contents=parts,config=config)
            if not stream:
                return [await client.aio.models.generate_content(**kwargs)]
            chunks=await client.aio.models.generate_content_stream(**kwargs)
            result=[]
            async for chunk in chunks:
                result.append(chunk)
                if live and chunk.text:emit(chunk.text)
            return result
        # Bound the whole stream, including intervals between partial chunks.
        async def guarded():
            task=asyncio.create_task(collect())
            try:
                while not task.done():
                    self.checkpoint()
                    await asyncio.wait([task],timeout=.15)
                return task.result()
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task,return_exceptions=True)
        chunks=self.loop.run_until_complete(asyncio.wait_for(guarded(),seconds))
        self.account(model,chunks)
        self.checkpoint()
        if live:live("".join(pieces) or "".join(c.text or "" for c in chunks))
        return chunks

    def close(self,client):
        try:
            from auto_upload.ai_routes import Writer
            if client:self.loop.run_until_complete(client.aclose() if isinstance(client,Writer) else client.aio.aclose())
            self.loop.run_until_complete(self.loop.shutdown_asyncgens())
        finally:
            self.loop.close()
