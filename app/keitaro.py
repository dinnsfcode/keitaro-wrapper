import httpx


class TrackerError(Exception):
    def __init__(self, message, status=502):
        self.message, self.status = message, status
        super().__init__(message)


class KeitaroClient:
    def __init__(self, settings, transport=None):
        if not settings.keitaro_api_key.get_secret_value():
            raise TrackerError('Укажите KEITARO_API_KEY в .env и перезапустите сервер.', 503)
        self.transport = transport
        self.base = settings.keitaro_base_url.rstrip('/')
        self.key = settings.keitaro_api_key.get_secret_value()

    async def request(self, method, path, data=None):
        # No retries for writes: a timeout does not prove a mutation failed.
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=False, transport=self.transport) as client:
                response = await client.request(method, self.base + path, headers={'Api-Key': self.key}, json=data)
        except httpx.TimeoutException:
            raise TrackerError('Keitaro не ответил вовремя. Результат операции неизвестен; обновите данные перед повтором.', 504)
        except httpx.RequestError:
            raise TrackerError('Нет связи с Keitaro. Проверьте адрес и подключение.')
        if response.is_error or response.is_redirect:
            messages = {401: 'Keitaro отклонил API-ключ.', 403: 'Keitaro запретил доступ.', 404: 'Объект не найден в Keitaro.', 429: 'Слишком много запросов к Keitaro. Попробуйте позже.'}
            raise TrackerError(messages.get(response.status_code, f'Keitaro вернул ошибку {response.status_code}. Проверьте журнал стенда.'), response.status_code if response.status_code in (404, 409, 422, 429) else 502)
        if not response.content:
            if method == 'DELETE':
                return None
            raise TrackerError('Keitaro вернул пустой ответ. Проверьте журнал перед повтором операции.')
        try:
            result = response.json()
            if not isinstance(result, (dict, list)) and not (method == 'DELETE' and result is None):
                raise TrackerError('Keitaro вернул неожиданный формат ответа.')
            return result
        except ValueError:
            raise TrackerError('Keitaro вернул ответ, который не удалось прочитать.')

