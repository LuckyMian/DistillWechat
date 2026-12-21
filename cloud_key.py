"""DeepSeek credentials scoped to this Windows user and account directory."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import tempfile

import win32crypt


def _location(home):
    identity=os.path.normcase(str(Path(home).resolve())).encode('utf-8')
    entropy=hashlib.sha256(identity).digest()
    root=Path(os.environ['LOCALAPPDATA'])/'DistillWechatCredentials'
    return root/(entropy.hex()+'.dpapi'),entropy


def _validate(token):
    token=token.strip()
    if not token or not token.isascii() or not token.isprintable() or ' ' in token:
        raise RuntimeError('请检查 DeepSeek 密钥，不能留空或包含空格、换行和非英文字符')
    return token


def load(home):
    path,entropy=_location(home)
    try:
        try:
            encrypted=path.read_bytes()
        except FileNotFoundError:
            return ''
        _,data=win32crypt.CryptUnprotectData(encrypted,entropy,None,None,1)
        return _validate(data.decode('ascii'))
    except Exception:
        raise RuntimeError('无法解密本账号的 DeepSeek 密钥，请在原 Windows 用户下打开或重新保存') from None


def save(home,token):
    path,entropy=_location(home)
    token=_validate(token)
    temp=None
    try:
        # CRYPTPROTECT_UI_FORBIDDEN only. Never set CRYPTPROTECT_LOCAL_MACHINE.
        encrypted=win32crypt.CryptProtectData(token.encode('ascii'),'DistillWechat',entropy,None,None,1)
        path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
            temp=Path(f.name)
            f.write(encrypted)
        temp.replace(path)
    except Exception:
        raise RuntimeError('无法为当前 Windows 用户保存 DeepSeek 密钥') from None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def clear(home):
    path,_=_location(home)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        raise RuntimeError('无法清除当前账号的 DeepSeek 密钥') from None


def test(token):
    """Check model access only. Never submit a prompt or include response bodies in errors."""
    token=_validate(token)
    try:
        conn=http.client.HTTPSConnection('api.deepseek.com',timeout=15)
        try:
            conn.set_debuglevel(0)
            conn.request('GET','/models',headers={'Authorization':'Bearer '+token})
            response=conn.getresponse()
            status=response.status
            body=response.read(1_000_000) if status==200 else None
        finally:
            conn.close()
    except Exception:
        raise RuntimeError('无法连接 DeepSeek，请检查网络、证书或连接超时') from None
    if status!=200:
        reason={401:'密钥无效或已失效',402:'余额不足',403:'没有访问权限',429:'请求过于频繁'}
        raise RuntimeError(f'DeepSeek 检测失败（HTTP {status}）'+reason.get(status,'请稍后重试'))
    try:
        models=json.loads(body)['data']
        if not isinstance(models,list): raise ValueError
        ids=[model['id'] for model in models]
    except (ValueError,TypeError,KeyError):
        raise RuntimeError('DeepSeek 返回的模型列表格式异常') from None
    if 'deepseek-flash' not in ids:
        raise RuntimeError('此密钥的可用模型中没有 deepseek-flash')
    return 'DeepSeek 密钥验证通过，可访问 deepseek-flash'
