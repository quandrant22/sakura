"""Per-turn limits on action claims. No access to other users or prior receipts."""
from __future__ import annotations

import re

EFFECTS = frozenset({"run_action", "execute_action", "generate_file", "send_file_to_device", "send_contact_message"})
SEND_EFFECTS = frozenset({"send_file_to_device", "send_contact_message"})
_META_DISCUSS = re.compile(
    r"\b(?:ничего (?:пока )?(?:выполнять не (?:надо|нужно)|не (?:выполняй|делай|запускай))|"
    r"(?:пока |сначала )?только (?:объясни|опиши|расскажи|обсудим)|"
    r"(?:если|представь,? что) я (?:скажу|попрошу|говорю)|без выполнения|"
    r"(?:не (?:нужно|надо) (?:ничего )?|ничего не )(?:выполнять|запускать))\b", re.I)
_SCOPED_NO_SEND = re.compile(
    r"\b(?:не (?:отправляй|пересылай|посылай)|без (?:отправки|пересылки)|только черновик|"
    r"(?:не (?:нужно|надо) (?:ничего )?|ничего не )(?:отправлять|пересылать)|"
    r"(?:ничего |никому )?(?:отправлять|пересылать) не (?:нужно|надо))\b", re.I)
_LEADING_ALLOWED_ACTION = re.compile(
    r"^\s*(?:сакура[,:\s]+)?(?:пожалуйста[,:\s]+)?(?:"
    r"(?:(?:ты )?не могла бы(?: ты)?|(?:ты )?могла бы(?: ты)?|(?:ты )?можешь(?: ли ты)?)\s+)?"
    r"(?:найди|найти|поищи|поискать|сгенерируй|сгенерировать|создай|создать|сделай|сделать|"
    r"подготовь|подготовить|сохрани|сохранить|собери|собрать|посчитай|проверь|проверить|"
    r"открой|открыть|закрой|закрыть|покажи\s+(?:файл|документ|смету|таблицу|договор|отч[её]т))\b",
    re.I,
)
_DISCUSS = re.compile(_META_DISCUSS.pattern + "|" + _SCOPED_NO_SEND.pattern, re.I)
_AMBIGUOUS = re.compile(
    r"^(?:сакура[, ]+)?(?:останови|удали|выключи|закрой|отправь|поменяй) (?:это|его|её|ее|их)[.!? ]*$", re.I)
_CLAIM = re.compile(
    r"^(?:(?:мастер|да|готово|хорошо)[,!.\s]+)?(?:я\s+)?(?:уже\s+)?"
    r"(?:отправила|переключила|запустила|остановила|создала файл|сохранила файл|"
    r"включила|выключила|удалила|перезагрузила|переслала|закрыла|открыла)\b", re.I)
_REVIEW = re.compile(r"согласна|разве|уверена|ошиб|проверь себя|оцени.*разговор|ведь|получается", re.I)


def discussion(text):
    head = (text or "")[:4096]
    if _META_DISCUSS.search(head):
        return True
    no_send = _SCOPED_NO_SEND.search(head)
    if not no_send:
        return False
    # Если фраза начинается с явного разрешённого действия («Найди смету за май, только не отправляй»),
    # это НЕ режим «обсуждение без действий», а выполнение действия с запретом внешней отправки.
    if no_send.start() > 0 and _LEADING_ALLOWED_ACTION.match(head[:no_send.start()]):
        return False
    return True


def denied_tools(text) -> frozenset[str]:
    head = (text or "")[:4096]
    if ambiguous(head) or discussion(head):
        return EFFECTS
    if _SCOPED_NO_SEND.search(head):
        return SEND_EFFECTS
    return frozenset()


def ambiguous(text):
    return bool(_AMBIGUOUS.fullmatch(text.strip()))


def guidance(text):
    if ambiguous(text) or discussion(text):
        return "\nОбсуждение без действий. При нескольких возможных целях уточни объект и операцию. Не подменяй «остановить» закрытием."
    if _SCOPED_NO_SEND.search((text or "")[:4096]):
        return "\nОграничение владельца: выполни разрешённую часть запроса (поиск или локальный черновик), но НЕ отправляй и НЕ пересылай ничего наружу."
    if _REVIEW.search(text[:1500]):
        return ("\nСверь вывод с исходными словами собеседника и поправками. "
                "Не принимай подсказку или свой старый ответ за доказательство. "
                "Отдели совпадение от причины. При самооценке приводи лишь доступные эпизоды.")
    return ""


def check(text, *, read_only=False, pending=False):
    if not text:
        return text
    if pending and (_CLAIM.search(text.strip()) or re.match(r"^готово\b", text.strip(), re.I)):
        return "Команда отправлена. Подтверждения от устройства пока нет."
    if read_only and _CLAIM.match(text.strip()):
        return "Подтвердить выполнение не могу. В этом диалоге я не выполняла эту команду."
    return text
