import json
import urllib.error
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(url, *, service, data=None, headers=None, method=None, timeout=15):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        return urllib.request.build_opener(NoRedirect()).open(req, timeout=timeout)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"{service}がHTTP {error.code}を返しました") from None
    except OSError:
        raise RuntimeError(f"{service}への接続に失敗しました") from None


def read_json(url, **kwargs):
    try:
        with request(url, **kwargs) as response:
            value = json.load(response)
    except OSError:
        raise RuntimeError(f"{kwargs['service']}の応答を読み取れません") from None
    if not isinstance(value, dict):
        raise ValueError(f"{kwargs['service']}の応答がJSONオブジェクトではありません")
    return value
