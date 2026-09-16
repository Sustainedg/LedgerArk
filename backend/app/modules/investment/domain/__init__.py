"""投资模块的领域层：**纯函数，零 IO**。

只依赖 ``app.domain``（与 ``modules/personal/domain/`` 同一惯例）——
领域层不 import ``app.services``，也不碰仓储。
"""
