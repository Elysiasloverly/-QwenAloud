# QwenAloud

TXT 文本阅读器，集成阿里云 Qwen-TTS（DashScope API），将文本转为语音并朗读。

## 功能

- 打开/编辑 TXT 文件
- 朗读全文或选中文字
- 多音色选择（Cherry / Dylan / Jada 等）
- 长文本自动分块（每段 ≤300 字符，避免超出 API 512 token 限制）
- 保存音频为 WAV 文件

## 依赖

```
PyQt6>=6.5
dashscope>=2.21.9
pygame>=2.5
```

## 安装

```bash
pip install -r requirements.txt
```

## 使用

```bash
# Windows: 双击 run.bat 或 run.vbs
# 命令行:
python tts_reader.py
```

首次使用请先在「设置 → 偏好设置」填入 [DashScope API Key](https://dashscope.console.aliyun.com/apiKey)。

