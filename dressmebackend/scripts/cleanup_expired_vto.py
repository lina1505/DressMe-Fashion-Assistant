"""Remove expired private VTO photos/renders. Run periodically on a trusted host.

python -m scripts.cleanup_expired_vto
"""
from __future__ import annotations
from datetime import datetime,timezone,timedelta
import json,shutil
from app.core import p1_config as conf


def main():
    root=conf.VTO_ROOT/'users'
    count=0
    if not root.is_dir():
        print('No VTO sessions to clean')
        return
    cutoff=datetime.now(timezone.utc)-timedelta(hours=conf.VTO_TTL_HOURS)
    for user in root.iterdir():
        if not user.is_dir() or user.is_symlink(): continue
        for session in user.iterdir():
            if not session.is_dir() or session.is_symlink(): continue
            path=session/'state.json'
            try:
                data=json.loads(path.read_text(encoding='utf8'))
                expiry=datetime.fromisoformat(data['created_at'])
            except (OSError,KeyError,ValueError,json.JSONDecodeError):
                continue
            if expiry<cutoff:
                shutil.rmtree(session)
                count+=1
    print('Expired VTO sessions deleted:',count)

if __name__=='__main__':main()
