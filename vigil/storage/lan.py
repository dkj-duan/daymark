"""局域网设备直传的存取 Mixin（配对设备 + 传输记录），由 storage.core.Storage 组合。

两表都不进云同步：配对密钥是本机私有的（DPAPI 加密），传输记录只是本机流水。
"""
import logging

from .util import now_ms

log = logging.getLogger("vigil.storage.lan")

LAN_PEER_FIELDS = ("device_id", "name", "secret", "last_ip", "last_port",
                   "paired_at", "last_seen", "key_ver")
LAN_TRANSFER_FIELDS = ("id", "direction", "peer_id", "peer_name", "file_name",
                       "size", "state", "local_path", "error",
                       "created_at", "updated_at")


class LanStorageMixin:
    # ---------- 配对设备 ----------

    def save_lan_peer(self, device_id: str, name: str, secret: str,
                      ip: str = "", port: int = 0, key_ver: int = 0) -> dict:
        """新增或更新配对设备（同 device_id 覆盖：密钥换了也只留一份）。

        key_ver 记的是「这行密钥按哪版规则推出来的」——凭据推导方式变更后
        老行对不上，读取方据此标成「需重新配对」。
        """
        did = str(device_id or "").strip()
        if not did:
            return {}
        now = now_ms()
        self._execute(
            "INSERT INTO lan_peers (device_id, name, secret, last_ip,"
            " last_port, paired_at, last_seen, key_ver) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(device_id) DO UPDATE SET name=excluded.name,"
            " secret=excluded.secret, last_ip=excluded.last_ip,"
            " last_port=excluded.last_port, key_ver=excluded.key_ver,"
            " last_seen=excluded.last_seen",
            (did, str(name or "")[:60], str(secret or ""), str(ip or "")[:64],
             int(port or 0), now, now, int(key_ver or 0)))
        return self.get_lan_peer(did) or {}

    def get_lan_peer(self, device_id: str):
        return self._fetch_one(
            "SELECT * FROM lan_peers WHERE device_id = ?", (str(device_id or ""),))

    def list_lan_peers(self) -> list:
        return self._fetch_all(
            "SELECT * FROM lan_peers ORDER BY paired_at DESC")

    def delete_lan_peer(self, device_id: str) -> bool:
        self._execute("DELETE FROM lan_peers WHERE device_id = ?",
                      (str(device_id or ""),))
        return True

    def touch_lan_peer(self, device_id: str, ip: str = "", port: int = 0) -> bool:
        """传输成功后刷新对方地址与在线时间（对方换了 IP 也能继续用）。"""
        self._execute(
            "UPDATE lan_peers SET last_ip = ?, last_port = ?, last_seen = ?"
            " WHERE device_id = ?",
            (str(ip or "")[:64], int(port or 0), now_ms(), str(device_id or "")))
        return True

    # ---------- 传输记录 ----------

    def add_lan_transfer(self, tid: str, direction: str, peer_id: str,
                         peer_name: str, file_name: str, size: int,
                         state: str, local_path: str = "", error: str = "") -> dict:
        now = now_ms()
        self._execute(
            "INSERT OR REPLACE INTO lan_transfers (id, direction, peer_id,"
            " peer_name, file_name, size, state, local_path, error,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (str(tid or ""), str(direction or ""), str(peer_id or "")[:64],
             str(peer_name or "")[:60], str(file_name or "")[:200],
             int(size or 0), str(state or ""), str(local_path or "")[:512],
             str(error or "")[:400], now, now))
        return self.get_lan_transfer(tid) or {}

    def update_lan_transfer(self, tid: str, **fields) -> bool:
        allowed = {k: v for k, v in fields.items()
                   if k in ("state", "local_path", "error", "size")}
        if not allowed:
            return False
        sets = ", ".join(f"{k} = ?" for k in allowed)
        args = [*allowed.values(), now_ms(), str(tid or "")]
        self._execute(
            f"UPDATE lan_transfers SET {sets}, updated_at = ? WHERE id = ?", args)
        return True

    def get_lan_transfer(self, tid: str):
        return self._fetch_one(
            "SELECT * FROM lan_transfers WHERE id = ?", (str(tid or ""),))

    def delete_lan_transfer(self, tid: str) -> bool:
        """删掉一条传输记录（文件被用户删了，记录跟着走，别留打不开的僵尸行）。"""
        self._execute("DELETE FROM lan_transfers WHERE id = ?", (str(tid or ""),))
        return True

    def list_lan_transfers(self, limit: int = 50, direction: str = "") -> list:
        sql = "SELECT * FROM lan_transfers"
        args: list = []
        if direction:
            sql += " WHERE direction = ?"
            args.append(str(direction))
        sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
        args.append(max(1, int(limit or 50)))
        return self._fetch_all(sql, tuple(args))
