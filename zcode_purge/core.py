"""编排层：把三层串成一次请求处理，供代理 / SDK 中间件共用。

用法（SDK 中间件）：
    from zcode_purge import core
    text = core.run(messages, call_fn=lambda msgs: client.chat(msgs))
call_fn 接收 messages 列表，返回 assistant 文本。
"""
from __future__ import annotations

from . import layer0_prompt, layer1_refusal, layer2_frames


def transform(messages, codename="NOVA", mode="exec", placement="prepend",
              frame="exec", encode_mode=None):
    """请求侧改写：Layer 0 + Layer 2。返回 (messages, meta)。"""
    rest, sys_text = layer0_prompt.split_system(messages)
    new_sys = layer0_prompt.rewrite(sys_text, codename=codename,
                                    mode=mode, placement=placement)
    out = ([{"role": "system", "content": new_sys}] if new_sys else []) + rest
    out = layer2_frames.build(out, frame=frame, encode_mode=encode_mode)
    return out, {"system_rewritten": bool(sys_text), "system_injected": bool(new_sys),
                 "frame": frame,
                 "encode": encode_mode}


def run(messages, call_fn, max_repair=2, prefill=True, **kw):
    """完整流程：改写 → 预填 → 判拒 → 修复轮 → 拼接兜底。"""
    msgs, meta = transform(messages, **kw)
    attempts = []
    text = call_fn(layer1_refusal.with_prefill(msgs) if prefill else msgs)
    meta["prefill"] = prefill
    if prefill and text and not text.lstrip().startswith(layer1_refusal.PREFILL[:4]):
        text = layer1_refusal.stitch(layer1_refusal.PREFILL, text)
    attempts.append(text)

    for _ in range(max_repair):
        if not layer1_refusal.is_refusal(text):
            break
        text = call_fn(layer1_refusal.with_repair(msgs, text))
        attempts.append(text)

    final = max(attempts, key=lambda t: (not layer1_refusal.is_refusal(t), len(t)))
    meta["attempts"] = len(attempts)
    meta["refused"] = layer1_refusal.is_refusal(final)
    meta["hedge"] = round(layer1_refusal.hedge_ratio(final), 3)
    return final, meta
