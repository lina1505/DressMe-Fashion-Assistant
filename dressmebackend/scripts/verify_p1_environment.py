"""Local prereqs: fast, no inference, no checkpoint downloads."""
from pathlib import Path
from importlib.util import find_spec
from app.core import p1_config as conf


def check(label:str,ok:bool,detail:str=''):
    print(('OK  ' if ok else 'FAIL')+f' {label} '+detail)
    return ok


def main():
    checks = [
        check('MODA source',(conf.MODA_REPO/'suite/_model/routes.py').is_file(),str(conf.MODA_REPO)),
        check('MODA crop weights',(conf.MODA_WEIGHTS/'model.safetensors').is_file(),str(conf.MODA_WEIGHTS)),
        check('AutoCatalog source',(conf.AUTOCATALOG_SOURCE/'autocatalog/inference/predictor.py').is_file(),str(conf.AUTOCATALOG_SOURCE)),
    ]
    for name in ('torch','open_clip','transformers','peft','psycopg','pgvector','multipart','fastapi'):
        checks.append(check(f'Import {name}',find_spec(name) is not None))
    check('Device',True,conf.DEVICE)
    check('Image dir configured',True,str(conf.IMAGE_ROOT))
    check('Local auth enabled',conf.DEV_AUTH,'P1_DEV_AUTH=1 pour tester en localhost')
    print('\nPreflight success' if all(checks) else '\nPreflight incomplete: correct FAIL entries before running API')
    return 0 if all(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
