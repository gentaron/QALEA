"""Optional local Qwen3 summary. Never loads remote code or raw measurements."""

import json
from pathlib import Path


def public_metrics(report):
    return dict(
        source=report["source"],
        signals=report["signals"],
        accuracy_pct={
            r["model"]: round(100 * r["accuracy"], 2)
            for r in report["models"]
            if r["task"] == "next_bit"
        },
    )


def explain(report, directory):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    metrics = public_metrics(report)
    path = Path(directory).resolve(strict=True)
    if not path.is_dir():
        raise ValueError("expected local Qwen3-0.6B directory")
    torch.set_num_threads(2)
    tokenizer = AutoTokenizer.from_pretrained(  # local files only  # nosec B615
        path, local_files_only=True, trust_remote_code=False
    )
    model = AutoModelForCausalLM.from_pretrained(  # local files only  # nosec B615
        path,
        local_files_only=True,
        use_safetensors=True,
        trust_remote_code=False,
        dtype="auto",
    ).eval()
    if model.config.model_type != "qwen3":
        raise ValueError("Qwen3 required")
    messages = [
        {
            "role": "system",
            "content": "日本語で予測精度を簡潔に比較。数値を変えない。synthetic は合成データ。乱数の安全性や量子性について結論を出さない。",
        },
        {
            "role": "user",
            "content": "次の実験で repeat と lstm に精度差がありますか？ "
            + json.dumps(metrics),
        },
    ]
    prompt = tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True, enable_thinking=False
    )
    tokens = tokenizer(prompt, return_tensors="pt")
    with torch.inference_mode():
        out = model.generate(**tokens, max_new_tokens=96, do_sample=False)
    return tokenizer.decode(
        out[0, tokens.input_ids.shape[1] :], skip_special_tokens=True
    ).strip()
