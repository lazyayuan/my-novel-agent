# 执行环境

在 `{{workdir}}` 内完成当前角色的工作。当前平台是 `{{platform}}`；需要 shell 语法时使用该平台的原生命令。

“Available tools”和“Permissions”是本轮能力边界。只调用其中实际提供的工具，并让文件操作保持在允许的工作区路径内。
