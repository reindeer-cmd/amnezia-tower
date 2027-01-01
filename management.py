"""Compatibility facade for the dashboard backend package.

The implementation is split across backend modules:
  core        - DB schema, SSH helpers, QR/config encoding, validation
  awg         - AmneziaWG probe/install/config/users
  xray        - Xray probe/CRUD/config generation
  cloudflare  - Cloudflare Worker settings/origin/deploy
  servers     - server CRUD/detail, user dispatch, monitoring
  services    - per-server services (DNS, Telegram proxy, provisioning)
  jobs        - background jobs, progress and target locking
  panel_users - unified panel users, service assignments, quotas
  tracker     - tower-side per-server info/metrics collection and history
  database    - tower SQLite export/import validation and metadata
  enforcement - server-side offline panel-user policy enforcement
"""
from backend import core, awg, xray, cloudflare, servers
try:
    from backend import services
except Exception:
    services = None
from backend import jobs, panel_users, tracker, database, enforcement
_modules = [core, awg, xray, cloudflare, servers, jobs, panel_users, tracker, database, enforcement]
if services is not None:
    _modules.append(services)
for _m in _modules:
    for _k, _v in vars(_m).items():
        if not _k.startswith("__"):
            globals()[_k] = _v
