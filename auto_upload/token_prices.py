"""Reference rates in USD per million tokens. User prices take precedence."""
from math import isfinite
from auto_upload.ai_routes import FREE_MODELS, QWEN_GROQ

# https://console.groq.com/docs/model/{model_id} — uncached text input and output.
REFERENCE = {
    "groq:"+QWEN_GROQ: (0.80, 4.00),
    "groq:openai/gpt-oss-120b": (0.33, 0.71),
    "groq:openai/gpt-oss-20b": (0.17, 0.36),
}


def zero_price(model):
    # Only routes where ai_routes.complete also enforces max_price=0.
    return model.startswith("openrouter:") and model.partition(":")[2] in FREE_MODELS


def prices_for(settings, model):
    if zero_price(model):
        return (0.,0.)
    result=[]
    for i,default in enumerate(REFERENCE.get(model,(0.,0.)),6):
        try:
            price=float(settings.value(f"tokenPrices/{model}/{i}",default))
        except (ValueError,TypeError):
            price=0.
        result.append(price if isfinite(price) and price>0 else 0.)
    return tuple(result)


def budget_notice(model, cap, rates):
    if not cap or zero_price(model):
        return ""
    if not all(rates):
        return f"{model} · Chưa có đơn giá. Nhập USD vào và USD ra trong Báo cáo → Chất lượng và chi phí AI."
    maximum=int(cap*1e6/rates[1])
    if maximum<1000:
        return f"{model} · Ngưỡng {cap:g} USD chỉ đủ tối đa {maximum} token đầu ra trước khi trừ đầu vào. Bài có thể bị cắt."
    return ""
