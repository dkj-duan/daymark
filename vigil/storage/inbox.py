"""SQLite operations for items captured into the local inbox."""
import uuid

from .util import like_all, now_ms


class InboxStorageMixin:
    def add_inbox_item(self, source: str, title: str, body: str, source_ref: str, assets: list) -> dict:
        item_id = uuid.uuid4().hex
        now = now_ms()
        with self.transaction():
            self._execute(
                'INSERT INTO inbox_items (id, source, source_ref, title, body, created_at, updated_at) '
                'VALUES (?, ?, ?, ?, ?, ?, ?)', (item_id, source, source_ref, title, body, now, now))
            for position, (sha, name) in enumerate(assets):
                self._execute('INSERT INTO inbox_assets (item_id, position, sha256, name) VALUES (?, ?, ?, ?)',
                              (item_id, position, sha, name))
            self._emit_change('inbox')
        return self.get_inbox_item(item_id)

    def get_inbox_item(self, item_id: str) -> dict | None:
        item = self._fetch_one('SELECT * FROM inbox_items WHERE id = ?', (item_id,))
        if item is not None:
            item['assets'] = self._fetch_all(
                'SELECT a.position, a.sha256, a.name, b.mime, b.size FROM inbox_assets a '
                'JOIN blobs b ON b.sha256 = a.sha256 WHERE a.item_id = ? ORDER BY a.position', (item_id,))
        return item

    def get_inbox_asset(self, item_id: str, position: int):
        return self._fetch_one(
            'SELECT a.name, b.rel_path FROM inbox_assets a JOIN blobs b ON b.sha256 = a.sha256 '
            'WHERE a.item_id = ? AND a.position = ?', (item_id, position))

    def delete_inbox_item(self, item_id: str):
        with self.transaction():
            self._execute('DELETE FROM inbox_assets WHERE item_id = ?', (item_id,))
            self._execute('DELETE FROM inbox_items WHERE id = ?', (item_id,))
            self._emit_change('inbox')

    def list_inbox_items(self, state: str, query: str, limit: int, offset: int, *, created_between=None) -> dict:
        where = ' WHERE state = ?'
        args = [state]
        if created_between is not None:
            where += ' AND created_at >= ? AND created_at < ?'
            args.extend(created_between)
        if query:
            condition, search_args = like_all(('title', 'body'), query)
            if condition:
                where += ' AND ' + condition
                args.extend(search_args)
        # 列表只需要摘要和附件数，避免首页取回所有正文及文件元数据。
        projection = ('id, source, title, substr(body, 1, 240) AS preview, state, target_kind, target_id, '
                      'created_at, (SELECT COUNT(*) FROM inbox_assets WHERE item_id = inbox_items.id) AS asset_count')
        items = self._fetch_all(f'SELECT {projection} FROM inbox_items{where} '
                                'ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?', (*args, limit, offset))
        total = self._fetch_one(f'SELECT COUNT(*) FROM inbox_items{where}', args, lambda row: row[0])
        return {'items': items, 'total': total}

    def finish_inbox_item(self, item_id: str, state: str, kind: str = '', target_id: str = '') -> bool:
        result = self._execute(
            "UPDATE inbox_items SET state = ?, target_kind = ?, target_id = ?, updated_at = ? "
            "WHERE id = ? AND state = 'pending'", (state, kind, target_id, now_ms(), item_id))
        ok = result.rowcount == 1
        if ok:
            self._emit_change('inbox')
        return ok
