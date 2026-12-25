将内嵌运行环境放置在此目录（制作小白绿色整合包时使用）：

1. runtime/python/
   放置 Windows 嵌入式 Python（python.exe），启动脚本会优先使用它，实现零依赖免安装。

2. runtime/strata-cuda13/
   放置内嵌的默认 CUDA 13 推理引擎（如 Strata 组件或 llama-server.exe）。
   未放置时，启动器会自动检测本机已安装的 Strata 引擎，或在界面中引导小白一键下载。
