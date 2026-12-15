from urllib.parse import quote, urlparse

import httpx


class SupabaseStore:
    def __init__(self, url, anon_key, bucket, transport=None):
        parsed = urlparse(url)
        if parsed.scheme not in ('https', 'http') or not parsed.netloc:
            raise RuntimeError('SUPABASE_URL must be a valid project URL')
        if not anon_key:
            raise RuntimeError('SUPABASE_ANON_KEY is required when ICUGUARD_STORAGE=supabase')
        self.bucket = bucket
        headers = {
            'apikey': anon_key,
            'Authorization': f'Bearer {anon_key}',
        }
        self.rest = httpx.Client(
            base_url=f'{url.rstrip("/")}/rest/v1/',
            headers={**headers, 'Content-Type': 'application/json'},
            timeout=20,
            transport=transport,
        )
        self.storage = httpx.Client(
            base_url=f'{url.rstrip("/")}/storage/v1/',
            headers=headers,
            timeout=30,
            transport=transport,
        )

    @staticmethod
    def _checked(response):
        if response.is_error:
            raise RuntimeError(f'Supabase request failed with HTTP {response.status_code}')
        if not response.content:
            return None
        return response.json()

    def select(self, table, params):
        return self._checked(self.rest.get(table, params=params)) or []

    def insert(self, table, values):
        response = self.rest.post(
            table, json=values, headers={'Prefer': 'return=representation'})
        rows = self._checked(response) or []
        return rows[0] if rows else None

    def update(self, table, filters, values):
        response = self.rest.patch(
            table, params=filters, json=values,
            headers={'Prefer': 'return=representation'})
        return self._checked(response) or []

    def delete(self, table, filters):
        response = self.rest.delete(table, params=filters)
        self._checked(response)

    def rpc(self, function, values):
        return self._checked(self.rest.post(f'rpc/{function}', json=values))

    def upload(self, path, content, content_type):
        encoded_path = quote(path, safe='/')
        response = self.storage.post(
            f'object/{self.bucket}/{encoded_path}',
            content=content,
            headers={'Content-Type': content_type, 'x-upsert': 'false'},
        )
        return self._checked(response)

    def download(self, path):
        encoded_path = quote(path, safe='/')
        response = self.storage.get(f'object/{self.bucket}/{encoded_path}')
        if response.is_error:
            raise RuntimeError(f'Supabase Storage request failed with HTTP {response.status_code}')
        return response.content

    def delete_object(self, path):
        response = self.storage.request(
            'DELETE', f'object/{self.bucket}', json={'prefixes': [path]})
        self._checked(response)

    def close(self):
        self.rest.close()
        self.storage.close()
