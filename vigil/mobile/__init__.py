"""手机伴侣（原生 Android App）通信底座。

分层职责：
- auth.py       协议版本、HMAC-SHA256 防重放签名、一次性配对码、流式上传票据
- discovery.py  局域网 UDP 18688 自动发现应答器（自动跳过 Clash TUN）
- remote.py     受控电脑遥控动作与安全打开链接（严格校验 http/https）
- handlers.py   /mobile/v1/* 业务路由、能力声明、权限门禁与幂等去重
- bridge.py     独立固定端口 HTTP 服务与生命周期管理
"""
from .auth import PROTOCOL_VERSION, sign_request, verify_signature
from .bridge import MobileBridge

__all__ = [
    "MobileBridge",
    "PROTOCOL_VERSION",
    "sign_request",
    "verify_signature",
]
