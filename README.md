# Anima 反推台 V7.2

从参考图生成 Anima 标签、Krea2 / Qwen 英文描述、MOSS Caption 或 MOSS Layout JSON。支持图库、ComfyUI 工作流及可视化布局编辑。

## 启动

1. 安装 Python 3.10 或更高版本，包含 Tkinter。推荐使用 Python 3.12。
2. 在项目目录运行 `python -m pip install requests Pillow`，用于图库和图片处理。
3. Windows 双击 `start.bat`，或运行 `python launcher.py`，点击「启动服务」。无桌面环境可运行 `python server.py`。
4. 在网页设置里自行添加服务地址、密钥和模型。使用远程模型时，参考图与提示词会发给所选服务商。

## 功能

- MOSS Layout JSON 支持 5 组共 18 个预设，包含单人、多主体、物件、场景、文字与分镜。可指定宽高并编辑布局框。
- 启动器可调整背景和查看日志。可在本机 providers.json 配置 comfy_dir 与 model_dirs，分别指定 ComfyUI 和模型目录。
- 首次运行可以使用空配置。请勿提交 providers.json、个人背景、图库缓存或包含凭据的日志。示例文件 providers.example.json 不包含连接信息。
- 可选脚本 prompt-craft-v10.3/scripts/look.py 需要自行配置 GEMINI_ENDPOINT，地址中使用 {model} 占位符。

## Windows 打包

安装 PyInstaller 后，在项目根目录运行下列命令。将 dist 中的程序复制到项目根目录，与 server.py 及 assets 目录一起使用。

```bat
python -m PyInstaller --onefile --windowed --name "Anima Studio" --icon assets/icon.ico launcher.py
```

图标来自 Lucide，许可见 assets/studio/LICENSE.txt。prompt-craft-v10.3 保留其 MIT 许可。
