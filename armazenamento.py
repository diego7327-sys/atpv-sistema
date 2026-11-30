"""Armazenamento dos arquivos (documentos de clientes, comprovantes, NFS-e).

Se as variáveis R2_ACCOUNT_ID, R2_ACCESS_KEY, R2_SECRET_KEY e R2_BUCKET estiverem no Render,
os arquivos vão para o Cloudflare R2 (bucket privado com trava contra exclusão).
Sem elas — ou se o R2 falhar na hora de gravar — o arquivo fica no próprio banco, como antes.
Nada aqui apaga arquivo: a trava do bucket impede, e o sistema só esconde (lixeira).
"""
import os
import re
import uuid
from datetime import datetime

_cliente = None


def r2_config():
    c = {k: (os.environ.get(k) or '').strip() for k in ('R2_ACCOUNT_ID', 'R2_ACCESS_KEY', 'R2_SECRET_KEY', 'R2_BUCKET')}
    if not all(c.values()):
        return None
    c['ENDPOINT'] = (os.environ.get('R2_ENDPOINT') or '').strip() or \
        'https://%s.r2.cloudflarestorage.com' % c['R2_ACCOUNT_ID']
    return c


def r2_ativo():
    return r2_config() is not None


def _s3():
    global _cliente
    if _cliente is None:
        import boto3
        from botocore.config import Config
        c = r2_config()
        _cliente = boto3.client(
            's3', endpoint_url=c['ENDPOINT'], aws_access_key_id=c['R2_ACCESS_KEY'],
            aws_secret_access_key=c['R2_SECRET_KEY'], region_name='auto',
            config=Config(signature_version='s3v4', retries={'max_attempts': 3, 'mode': 'standard'},
                          connect_timeout=8, read_timeout=30))
    return _cliente


def chave_nova(nome, pasta='docs'):
    agora = datetime.utcnow()
    limpo = re.sub(r'[^A-Za-z0-9._-]+', '_', nome or 'arquivo')[-80:]
    return '%s/%04d/%02d/%s_%s' % (pasta, agora.year, agora.month, uuid.uuid4().hex, limpo)


def r2_gravar(chave, dados, mime):
    c = r2_config()
    _s3().put_object(Bucket=c['R2_BUCKET'], Key=chave, Body=dados, ContentType=mime or 'application/octet-stream')


def r2_ler(chave):
    c = r2_config()
    if not c:
        raise RuntimeError('Arquivo está no R2, mas as chaves do R2 não estão configuradas no Render.')
    r = _s3().get_object(Bucket=c['R2_BUCKET'], Key=chave)
    return r['Body'].read()
