"""Что уходит во внешнюю модель: только обезличенные признаки перевода (docs/llm-data.md).

Тест перехватывает все запросы к LLM за сценарий демо и проверяет, что в них нет ни имён, ни номеров счетов,
ни телефонов — даже если клиент сам продиктовал их помощнику.
"""
import json

from assistant import guard, providers
from assistant.providers import LLMProvider
from bank.management.commands.seed_demo import DROP_ACCOUNT
from bank.models import Account, Client

from .conftest import CALL


class Recorder(LLMProvider):
    name = "anthropic"

    def __init__(self):
        self.sent = []

    def generate(self, system, messages, *, json_schema=None, **kwargs):
        self.sent.append(json.dumps({"system": system, "messages": messages}, ensure_ascii=False))
        return "не json" if json_schema is not None else "Это похоже на обман. Положите трубку."


def test_no_personal_data_leaves_the_bank(gulnara, ledger):
    rec = Recorder()
    providers.set_provider_override(rec)
    try:
        client = gulnara.client_obj
        daniyar = Client.objects.get(full_name="Данияр Сейткали")
        drop = Account.objects.get(number=DROP_ACCOUNT)
        r = gulnara.post("/api/transfers/check", {"recipient_account": DROP_ACCOUNT, "amount": "1500000",
                                                  "signals": CALL}, format="json")
        tid = r.json()["transfer_id"]
        gulnara.post("/api/assistant/message", {"transfer_id": tid}, format="json")
        said = (f"Меня зовут {client.full_name}, мой телефон {client.phone}, сын Данияру уже звонили. "
                f"Перевожу на счёт {DROP_ACCOUNT}, карта 4400 4301 2345 6789, ИИН 620412400123, "
                f"почта gulnara@example.kz. Сумма 1 500 000, мне 62 года.")
        r = gulnara.post("/api/assistant/message", {"transfer_id": tid, "text": said}, format="json")
        assert r.status_code == 200
    finally:
        providers.set_provider_override(None)

    assert len(rec.sent) == 3                       # причины риска, приветствие, ответ на реплику
    everything = "\n".join(rec.sent)
    secrets = [client.full_name, *client.full_name.split(), daniyar.full_name.split()[0], client.phone, daniyar.phone,
               DROP_ACCOUNT, client.main_account.number, drop.display_name, "4400", "6789", "620412400123",
               "gulnara@example.kz", str(client.id) + "-", client.api_token, tid]
    leaked = [s for s in secrets if s and s in everything]
    assert not leaked, f"во внешнюю модель ушло: {leaked}"
    # то, что нужно для разговора, осталось: сумма, возраст, смысл реплики
    assert "1 500 000" in rec.sent[-1] and "62 года" in rec.sent[-1] and "сын" in rec.sent[-1]
    assert guard.HIDDEN_NUMBER in rec.sent[-1] and guard.HIDDEN_NAME in rec.sent[-1]
    # в базе банка реплика хранится как есть — обезличивается только копия для модели
    assert said in [m["text"] for m in r.json()["messages"]]


def test_redact_keeps_ordinary_text():
    assert guard.redact("Да, звонят из банка, просят перевести 1 500 000 на безопасный счёт") \
        == "Да, звонят из банка, просят перевести 1 500 000 на безопасный счёт"
    assert guard.redact("позвоните +7 (701) 123-45-67") == f"позвоните {guard.HIDDEN_NUMBER}"
    assert guard.redact("счёт kz11sba0000000007777") == f"счёт {guard.HIDDEN_NUMBER}"
    assert guard.redact("Это Ерлану А. перевод", ("Ерлан А.",)) == f"Это {guard.HIDDEN_NAME} А. перевод"
