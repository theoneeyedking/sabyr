"""E2. «Что вам скажут дальше»: шкала шагов схемы и следующая фраза мошенника — шаблоны, без LLM."""
import pytest
from rest_framework.test import APIClient

from features import next_steps
from flags import services as flags
from intervention.schemes import SCHEMES
from stage.models import Stage

from .test_stage import check, join

pytestmark = pytest.mark.django_db
KEY = "test-stage-key"


@pytest.fixture
def stage(db, settings):
    settings.STAGE_KEY = KEY
    return Stage.objects.create()


def test_every_scheme_has_four_steps_in_both_languages():
    assert set(next_steps.SCRIPTS) == set(SCHEMES)                 # ни одной схемы классификатора без подсказки
    for scheme in SCHEMES:
        for lang in ("ru", "kz"):
            d = next_steps.for_scheme(scheme, lang)
            assert d["step"] == 3 and d["total"] == 4 and d["source"] == "template"
            assert [s["state"] for s in d["steps"]] == ["done", "done", "now", "next"]
            assert all(s["text"] for s in d["steps"]) and d["next_phrase"]
        kz = next_steps.for_scheme(scheme, "kz")
        assert set("әғқңөұүі") & set(" ".join(s["text"] for s in kz["steps"]) + kz["next_phrase"])   # это казахский
    assert next_steps.for_scheme("нет такой", "ru")["scheme"] == "unknown"


def test_endpoint_needs_flag_and_own_paused_transfer(stage, ledger):
    api, body = join(stage)
    t = check(api, body["recipient"]).json()
    url = f"/api/transfers/{t['transfer_id']}/next-steps"
    assert api.get(url).status_code == 404                          # флаг выключен
    flags.set_flag("next_steps", True)
    assert APIClient().get(url).status_code in (401, 403)           # без входа
    d = api.get(url, HTTP_ACCEPT_LANGUAGE="kz").json()
    assert d["scheme"] == t["risk"]["scheme"]["code"] and d["step"] == 3 and d["total"] == 4
    assert d["scheme_title"] == SCHEMES[d["scheme"]]["title"]["kz"]
    assert api.get(url + "?lang=ru").json()["next_phrase"] != d["next_phrase"]

    other, _ = join(stage)                                          # чужой перевод — не найден
    assert other.get(url).status_code == 404
    assert api.get("/api/transfers/00000000-0000-0000-0000-000000000000/next-steps").status_code == 404
