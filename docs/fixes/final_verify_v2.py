import os, sys, json, django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "settings")
sys.path.insert(0, "/apps")
django.setup()

results = []
def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), name, detail)

import apps.system_mgmt.nats as n
from nats_client.registry import default_registry
import apps.system_mgmt.utils.group_filter_mixin as gfm
import apps.core.views.index_view as iv
import apps.system_mgmt.viewset.user_viewset as uv
import apps.system_mgmt.viewset.group_viewset as gv
import apps.cmdb.models.change_record as crm
import apps.cmdb.utils.change_record as cr
import apps.rpc.base as rb

marks = {
    "P1 normalize_group_id_set": getattr(gfm.normalize_group_id_set, "__bk_poc_p1__", None),
    "P2 RpcClient.request": getattr(rb.RpcClient.request, "__bk_poc_p2__", None),
    "P3 bk_lite_login": getattr(iv.bk_lite_login, "__bk_poc_p3__", None),
    "P4 create_user": getattr(uv.UserViewSet.create_user, "__bk_poc_p4__", None),
    "P5 create_group": getattr(gv.GroupViewSet.create_group, "__bk_poc_p5__", None),
    "P6 ChangeRecord.save": getattr(crm.ChangeRecord.save, "__bk_poc_p6__", None),
    "P7 mirror payload": getattr(cr._build_mirror_payload, "__bk_poc_p7__", None),
    "P8 nats.login": getattr(n.login, "__bk_poc_p8__", None),
}
for k, v in marks.items():
    check(k, bool(v))

check("registry synced", default_registry.registry["bklite.login"]["func"] is n.login)

from django.test import Client
from apps.alerts.models import AlarmStrategy
c = Client()
r = c.post("/api/v1/core/api/login/", data=json.dumps({"username": "admin", "password": "admin123"}), content_type="application/json")
check("login 200", r.status_code == 200)
tok = r.json().get("data", {}).get("token", "")
check("token non-empty", bool(tok))
H = {"HTTP_AUTHORIZATION": "Bearer " + tok, "HTTP_COOKIE": "current_team=1;"}

r2 = c.get("/api/v1/alerts/api/alarm_strategy/?page=1&page_size=1", **H)
check("GET alarm_strategy 200", r2.status_code == 200, "len=%d" % len(r2.content))

base = AlarmStrategy.objects.count()
payload = {"name": "__poc_probe__", "strategy_type": "instant", "team": [1], "is_active": True, "match_rules": [[{"key": "source_name", "value": ["RESTful"], "operator": "any_of"}]], "params": {"alert_template": {"title": "POC probe", "description": "probe"}}}
r3 = c.post("/api/v1/alerts/api/alarm_strategy/", data=json.dumps(payload), content_type="application/json", **H)
check("POST create 2xx", 200 <= r3.status_code < 300, "status=%d body=%s" % (r3.status_code, r3.content.decode()[:200]))
r4 = c.post("/api/v1/alerts/api/alarm_strategy/", data=json.dumps(payload), content_type="application/json", **H)
print("DUP POST status:", r4.status_code, "body:", r4.content.decode()[:300])

rows = AlarmStrategy.objects.filter(name="__poc_probe__")
for row in rows:
    rd = c.delete("/api/v1/alerts/api/alarm_strategy/%d/" % row.id, **H)
    print("cleanup delete", row.id, rd.status_code)
after = AlarmStrategy.objects.count()
check("DB back to baseline", after == base, "before=%d after=%d" % (base, after))
check("no probe rows", AlarmStrategy.objects.filter(name="__poc_probe__").count() == 0)

fails = [x for x in results if not x[1]]
print("SUMMARY:", len(results) - len(fails), "PASS /", len(fails), "FAIL")
sys.exit(1 if fails else 0)
