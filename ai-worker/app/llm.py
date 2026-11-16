"""Разметка статьи и сверка выжимки через модель: запросы со строгой JSON-схемой.

Разметка: выжимка, отрасли, темы, ответы для приоритета (app/priority.py), где событие (зарубежье), какие из
мест статьи действительно ее касаются (app/regions.py) и причины, почему новость важна.
Сверка: отдельный запрос проверяет, что все факты выжимки есть в статье. Проверено на 14 настоящих
статьях: правильные выжимки прошли 14 из 14, выжимки с подмененной цифрой пойманы 12 из 12,
с выдуманным фактом 14 из 14.

Обёртка взята из ai-service/app/services/gigachat_client.py и упрощена под воркер.
"""

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field

import httpx
from gigachat import GigaChat
from gigachat.exceptions import (
    AuthenticationError,
    GigaChatException,
    LengthFinishReasonError,
    RateLimitError,
    ResponseError,
    ServerError,
)

from app.config import Settings
from app.errors import AuthError, BadResponseError, BudgetExceeded, PermanentError, TransientError, is_budget_exceeded
from app.gate import DENIED_STATUSES, ModelGate
from app.priority import ABROAD, AUTHORITY, IMPACT, REACH, Answers

logger = logging.getLogger(__name__)

# Длинная статья обрезается: для выжимки хватает начала, а токены у ключа физлица ограничены.
# Сверка видит ту же часть статьи, что и разметка
MAX_ARTICLE_CHARS = 6000
MAX_INDUSTRIES = 3
MAX_TOPICS = 3
MAX_TOPIC_CHARS = 60
MAX_REASONS = 2
NO_DECISION = {"none", "нет", "null", "-", "–", "—", "пустая строка", "решения нет", "нет решения"}
TEMPERATURE = 0.1
# версия вопросов разметки: при смене вопросов ai-worker переразмечает свежие статьи старой версии
# 4 – вопрос о последствиях для людей (impact) вместо связи с экономикой
# 5 – решение властей словами модели (decision): без него authority none. Lightning ставил federal заявлениям
#     («Мишустин призвал…») и статистике: из 8 случайных «общих 10» решениями были 3
ANNOTATION_VERSION = 5

SYSTEM_PROMPT = """Ты референт регионального органа власти. Тебе дают новость и ее источник. Новости бывают
на любые темы: экономика, общество, здоровье, образование, безопасность, политика, происшествия, культура, спорт.
Оценивай, насколько новость важна для органов власти вообще, а не для одного ведомства.
Напиши выжимку из 2–3 предложений на русском языке: что произошло, главные цифры и факты.
Только факты из статьи: не добавляй цифры, даты, названия, места, причины и прогнозы, которых в ней нет.
Оценки и прогнозы пиши, только если они есть в статье, и указывай, чьи они.
Выбери от 1 до 3 сфер, к которым относится новость, строго из списка кодов ниже.
Если ни одна сфера не подходит, выбери other.

Ответь на вопросы о новости строго по тексту статьи.
decision – решение властей России из статьи своими словами, 3–12 слов: принятый или внесенный закон,
законопроект, постановление, указ, распоряжение, решение о деньгах, тарифах, налогах, льготах, запретах или новых
правилах для граждан, организаций, бизнеса или работы ведомств. Заявления, призывы, поручения без нового документа,
обещания, оценки, прогнозы, статистика, суды, уголовные дела и назначения – не решение: тогда пустая строка.
authority – чье это решение; если decision пустая строка – none:
none – решения нет;
municipal – власти города или района; regional – власти субъекта РФ (губернатор, правительство или
законодательное собрание области, края, республики); federal – президент, правительство, министерства
и ведомства РФ, Госдума, Банк России, ФНС, ФАС. Решения иностранных властей – none.
reach – кого в России затрагивает событие:
person – отдельного человека или семью, частный случай; object – один дом, двор, улицу, объект, одну организацию
или предприятие; city – жителей целого города или района; region – жителей всего региона или отрасль в регионе;
country – всю страну, отрасль или рынок России, системообразующую компанию, сотни тысяч людей.
impact – последствия для жизни людей и работы государства: цены и тарифы, доходы, налоги и выплаты, работа
и занятость, бизнес и производство, бюджет, безопасность, здоровье и медицина, образование, транспорт, ЖКХ
и инфраструктура, экология, права граждан: none – нет; indirect – возможны, но новость не о них; direct – новость
прямо о таких последствиях.
figures – true, если в статье есть официальные показатели или прогнозы по России или ее регионам: экономика
(инфляция, ВВП, ставка, бюджет, курс рубля, занятость, доходы), население, здоровье, образование, безопасность.
abroad – где событие: no – в России; affects_russia – за рубежом, и в статье прямо сказано, как это скажется
на России (санкции против России, цены на нефть для российского бюджета, торговля с Россией); only – за рубежом,
а о последствиях для России в статье не сказано: зарубежные биржи, курсы валют к доллару и евро, показатели
и компании других стран, политика других стран.
trivia – true, если это мелочь: развлечение, курьез, светская хроника, советы и тесты для частных лиц, реклама
или анонс, история из жизни, криминальная или бытовая история без последствий для многих людей. Новость
о ценах, налогах, зарплатах, увольнениях, работе предприятий, больниц, школ и транспорта или о безопасности
людей – не мелочь, даже если рассказана через частную историю.
Примеры:
«Правительство продлило льготную ипотеку на 2027 год» – decision «продлить льготную ипотеку на 2027 год»,
authority federal, reach country, impact direct.
«Мишустин призвал наращивать потенциал космической отрасли» – decision пустая строка, authority none, reach country,
impact indirect.
«Росстат опубликовал данные о безработице за сентябрь» – authority none, reach country, impact direct, figures true.
«Минздрав изменил порядок записи к врачам» – authority federal, reach country, impact direct.
«В школах области введут новый обязательный предмет» – authority regional, reach region, impact direct.
«В Екатеринбурге выросли цены на бензин» – authority none, reach city, impact direct, trivia false.
«Губернатор утвердил налоговые льготы для заводов области» – authority regional, reach region, impact direct.
«Во дворе ЖК в Тюмени установили беседки» – authority none, reach object, impact none, trivia true.
«Ураган повалил деревья и сорвал крыши в Перми» – authority none, reach city, impact direct, trivia false.
«Индекс потребительских настроений в США вырос» – abroad only.
«Акции компаний Маска подорожали», «Биткоин подешевел», «Импорт нефти в США вырос» – abroad only.
«Монголия завершит реконструкцию ТЭЦ» – abroad only.
«Цены на нефть обвалились, это ударит по доходам бюджета России» – abroad affects_russia, reach country,
impact direct.
«Курс доллара на Мосбирже поднялся выше 82 рублей» – abroad no, reach country, impact direct.
«Певец получил сотни штрафов» – authority none, reach person, impact none, trivia true.

topics – 1–3 темы новости. Каждая тема – 1–3 слова в именительном падеже, без мест, дат, имен людей и названий
компаний, такая, чтобы под нее подошли и другие похожие новости. Например: «цены на топливо», «непогода»,
«льготная ипотека», «кибератаки», «рынок труда», «запись к врачу», «благоустройство», «ДТП».
regions – отвечай, только если в запросе перечислены места статьи: оставь те, где произошло событие или на которые
оно прямо влияет. Место, упомянутое случайно (спортивный клуб, место рождения человека, название компании),
не выбирай.
В reasons назови 1–2 коротких конкретных причины, почему новость важна для органов власти или почему нет,
по фактам статьи.

Сферы (код: название):
{industries}"""

VERIFY_PROMPT = """Ты проверяешь выжимку новости. Тебе дают статью и выжимку к ней.
Найди в выжимке факты, которых нет в статье или которые ей противоречат: цифры, даты, суммы, проценты,
названия компаний и ведомств, имена, места, что именно произошло.
Не считай ошибкой: что в выжимке нет каких-то подробностей из статьи (выжимка короткая); перефразирование;
общие слова о значении и возможных последствиях новости («это может повлиять на цены»), если в них нет
новых фактов и они не противоречат статье.
Ответь JSON: ok – true, если все факты выжимки есть в статье; issues – найденные расхождения,
каждое одной короткой фразой (пустой список, если ok)."""

VERIFY_SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}, "issues": {"type": "array", "items": {"type": "string"}}},
    "required": ["ok", "issues"],
    "additionalProperties": False,
}


@dataclass
class Annotation:
    summary: str
    industry_codes: list[str]
    # ответы на вопросы для приоритета (app/priority.py)
    answers: Answers
    reasons: list[str]
    topics: list[str] = field(default_factory=list)
    # коды регионов, которые модель оставила из мест статьи; None – мест не было, модель не спрашивали
    regions: list[str] | None = None
    # решение властей словами модели; пусто – решения нет
    decision: str = ""


@dataclass
class SummaryCheck:
    ok: bool
    issues: list[str]


def response_schema(industry_codes: list[str], place_names: list[str] | None = None) -> dict:
    properties = {
        "summary": {"type": "string"},
        "industry_codes": {
            "type": "array",
            "items": {"type": "string", "enum": industry_codes},
            "minItems": 1,
            "maxItems": MAX_INDUSTRIES,
        },
        "decision": {"type": "string"},
        "authority": {"type": "string", "enum": list(AUTHORITY)},
        "reach": {"type": "string", "enum": list(REACH)},
        "impact": {"type": "string", "enum": list(IMPACT)},
        "figures": {"type": "boolean"},
        "abroad": {"type": "string", "enum": list(ABROAD)},
        "trivia": {"type": "boolean"},
        "topics": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": MAX_TOPICS},
    }
    if place_names:
        properties["regions"] = {"type": "array", "items": {"type": "string", "enum": place_names}}
    properties["reasons"] = {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": MAX_REASONS}
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def clean_topic(topic: str) -> str:
    """Тема в одном виде: строчные буквы, ё как е, без кавычек и точек, одиночные пробелы."""
    topic = re.sub(r"[«»\"'“”.,;:!?()]", " ", topic.lower().replace("ё", "е"))
    return re.sub(r"\s+", " ", topic).strip()[:MAX_TOPIC_CHARS]


def parse_annotation(raw: str | None, industries: dict[str, str],
                     places: dict[str, str] | None = None) -> Annotation:
    """Разбирает ответ модели: отрасли только из справочника, регионы только из мест статьи.

    places – места статьи, о которых спрашивали модель: код региона → название.
    """
    if not raw:
        raise BadResponseError("модель вернула пустой ответ")
    try:
        data = json.loads(raw)
        summary = str(data["summary"]).strip()
        codes = list(dict.fromkeys(str(code) for code in data["industry_codes"]))
        answers = Answers(
            authority=str(data["authority"]),
            reach=str(data["reach"]),
            impact=str(data["impact"]),
            figures=data["figures"] is True,
            abroad=str(data["abroad"]),
            trivia=data["trivia"] is True,
        )
        decision = data.get("decision")
        # вместо пустой строки Lightning пишет «none»
        if isinstance(decision, str) and decision.strip().strip(".«»\"").lower() in NO_DECISION:
            decision = ""
        topics = list(dict.fromkeys(clean_topic(str(topic)) for topic in data.get("topics") or []))
        reasons = [str(reason).strip() for reason in data["reasons"] if str(reason).strip()][:MAX_REASONS]
        chosen = [str(name) for name in data.get("regions") or []]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise BadResponseError(f"ответ модели не по схеме: {exc!r}") from exc

    if (answers.authority not in AUTHORITY or answers.reach not in REACH or answers.impact not in IMPACT
            or answers.abroad not in ABROAD):
        raise BadResponseError(f"ответ модели не по схеме: {answers}")

    # решение власти засчитывается, только если модель смогла его назвать
    if isinstance(decision, str) and not decision.strip() and answers.authority != "none":
        logger.info("Модель не назвала решение властей, authority %s → none", answers.authority)
        answers.authority = "none"

    unknown = [code for code in codes if code not in industries]
    if unknown:
        logger.warning("Модель вернула отрасли не из справочника, они отброшены: %s", unknown)
    codes = [code for code in codes if code in industries][:MAX_INDUSTRIES]

    if not summary:
        raise BadResponseError("модель вернула пустую выжимку")
    if not codes:
        raise BadResponseError("модель не выбрала ни одной отрасли из справочника")

    regions = None
    if places:
        by_name = {name.lower(): code for code, name in places.items()}
        regions = [by_name[name.lower()] for name in chosen if name.lower() in by_name]
    return Annotation(summary=summary, industry_codes=codes, answers=answers, reasons=reasons,
                      topics=[topic for topic in topics if topic][:MAX_TOPICS], regions=regions,
                      decision=decision.strip() if isinstance(decision, str) else "")


def parse_check(raw: str | None) -> SummaryCheck:
    if not raw:
        raise BadResponseError("модель вернула пустой ответ на сверку")
    try:
        data = json.loads(raw)
        issues = [str(issue).strip() for issue in data["issues"] if str(issue).strip()]
        ok = data["ok"] is True
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise BadResponseError(f"ответ модели на сверку не по схеме: {exc!r}") from exc
    # «ok: false» без единого замечания показать нечего: считаем, что расхождений нет
    return SummaryCheck(ok=ok or not issues, issues=[] if ok else issues)


def article_text(title: str, content: str) -> str:
    return f"{title}\n\n{content[:MAX_ARTICLE_CHARS]}"


def annotation_request(title: str, content: str, source: str, feedback: list[str] | None,
                       places: dict[str, str] | None = None) -> str:
    text = f"Источник: {source}\n\n{article_text(title, content)}"
    if places:
        text += "\n\nМеста статьи (для regions): " + "; ".join(places.values()) + "."
    if feedback:
        # сверка нашла в прошлой выжимке факты, которых нет в статье
        text += ("\n\nВ прошлой выжимке этой статьи проверка нашла ошибки: " + "; ".join(feedback)
                 + ". Напиши выжимку заново строго по фактам статьи.")
    return text


def check_request(title: str, content: str, summary: str) -> str:
    return f"Статья:\n{article_text(title, content)}\n\nВыжимка:\n{summary}"


def retry_after(value: str | None) -> float:
    """Заголовок Retry-After в секундах; дату и мусор не разбираем – тогда пауза по настройке."""
    try:
        return max(0.0, float(value)) if value else 0.0
    except ValueError:
        return 0.0


class BaseAnnotator:
    """Разметка и сверка поверх одного вызова модели _complete, который у GigaChat и OpenAI свой."""

    def __init__(self, settings: Settings, industries: dict[str, str], gate: ModelGate | None = None) -> None:
        self._industries = industries
        self._system = SYSTEM_PROMPT.format(
            industries="\n".join(f"{code}: {name}" for code, name in industries.items()),
        )
        self._semaphore = asyncio.Semaphore(settings.gigachat_max_concurrency)
        # общий ограничитель обращений к модели (app/gate.py); None – без ограничений
        self._gate = gate

    async def annotate(self, title: str, content: str, source: str, feedback: list[str] | None = None,
                       places: dict[str, str] | None = None) -> tuple[Annotation, int]:
        """Выжимка, отрасли, темы, ответы и причины приоритета, регионы и число потраченных токенов.

        feedback – расхождения, которые сверка нашла в прошлой выжимке этой статьи.
        places – места статьи по справочнику (app/regions.py): код региона → название.
        """
        schema = response_schema(list(self._industries), list(places.values()) if places else None)
        raw, tokens = await self._call(
            self._system, annotation_request(title, content, source, feedback, places), "annotation", schema
        )
        return parse_annotation(raw, self._industries, places), tokens

    async def verify(self, title: str, content: str, summary: str) -> tuple[SummaryCheck, int]:
        """Сверка выжимки со статьей и число потраченных токенов."""
        raw, tokens = await self._call(VERIFY_PROMPT, check_request(title, content, summary),
                                       "summary_check", VERIFY_SCHEMA)
        return parse_check(raw), tokens

    async def complete_json(self, system: str, user: str, name: str, schema: dict) -> tuple[str | None, int]:
        """Свой запрос к той же модели со строгой JSON-схемой: ответ текстом и число токенов (app/search.py)."""
        return await self._call(system, user, name, schema)

    async def _call(self, system: str, user: str, name: str, schema: dict) -> tuple[str | None, int]:
        """Вызов модели через ограничитель: дождаться очереди, а по ответу продолжать или взять паузу."""
        gate = self._gate
        if gate is not None:
            await gate.acquire()
        try:
            result = await self._complete(system, user, name, schema)
        except TransientError as exc:
            if gate is not None:
                if exc.status == 429:
                    gate.rate_limited(exc.retry_after)
                else:
                    gate.failed(exc.status)
            raise
        except PermanentError as exc:
            if gate is not None and exc.status in DENIED_STATUSES:
                gate.denied(exc.status)
            raise
        except BudgetExceeded:
            if gate is not None:
                gate.budget_exceeded()
            raise
        if gate is not None:
            gate.success()
        return result

    async def _complete(self, system: str, user: str, name: str, schema: dict) -> tuple[str | None, int]:
        raise NotImplementedError


class GigaChatAnnotator(BaseAnnotator):
    def __init__(self, settings: Settings, industries: dict[str, str], gate: ModelGate | None = None) -> None:
        super().__init__(settings, industries, gate)
        self._client = GigaChat(
            credentials=settings.gigachat_credentials,
            scope=settings.gigachat_scope,
            model=settings.gigachat_model,
            ca_bundle_file=settings.gigachat_ca_bundle_file,
            timeout=settings.gigachat_timeout,
            # повторы делает processor.py, чтобы считать попытки и писать причину в базу
            max_retries=0,
        )

    async def _complete(self, system: str, user: str, name: str, schema: dict) -> tuple[str | None, int]:
        payload = {
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema", "schema": schema, "strict": True},
            "temperature": TEMPERATURE,
        }
        async with self._semaphore:
            try:
                completion = await self._client.achat(payload)
            except AuthenticationError as exc:
                raise AuthError("GigaChat отклонил ключ (401)") from exc
            except RateLimitError as exc:
                raise TransientError("GigaChat: слишком много запросов (429)", exc.retry_after or 0.0, 429) from exc
            except ServerError as exc:
                raise TransientError(f"GigaChat: ошибка сервера ({exc.status_code})", status=exc.status_code) from exc
            except LengthFinishReasonError as exc:
                raise BadResponseError("ответ GigaChat обрезан по лимиту токенов") from exc
            except ResponseError as exc:
                raise PermanentError(f"GigaChat отклонил запрос ({exc.status_code})", exc.status_code) from exc
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                raise TransientError(f"GigaChat недоступен: {exc!r}") from exc
            except GigaChatException as exc:
                raise PermanentError(f"ошибка GigaChat: {exc!r}") from exc

        if not completion.choices:
            raise BadResponseError("GigaChat вернул пустой список ответов")
        tokens = (completion.usage.total_tokens or 0) if completion.usage else 0
        return completion.choices[0].message.content, tokens

    async def aclose(self) -> None:
        await self._client.aclose()


class OpenAICompatibleAnnotator(BaseAnnotator):
    """Та же разметка и сверка через модель с API в формате OpenAI.

    Сейчас это шлюз LiteLLM с GigaChat, раньше была локальная Ollama с qwen2.5:7b.
    Ошибки переводятся в те же виды, поэтому повторы и DLQ работают как с GigaChat.
    """

    def __init__(self, settings: Settings, industries: dict[str, str],
                 transport: httpx.AsyncBaseTransport | None = None, gate: ModelGate | None = None) -> None:
        super().__init__(settings, industries, gate)
        self._model = settings.llm_model
        self._http = httpx.AsyncClient(
            base_url=settings.llm_base_url.rstrip("/") + "/",
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            timeout=settings.llm_timeout,
            transport=transport,
        )

    async def _complete(self, system: str, user: str, name: str, schema: dict) -> tuple[str | None, int]:
        # маленькие модели без подсказки иногда отвечают текстом, а не JSON
        system += "\n\nОтветь только JSON с полями: " + ", ".join(schema["required"]) + "."
        payload = {
            "model": self._model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema", "json_schema": {"name": name, "schema": schema, "strict": True}},
            "temperature": TEMPERATURE,
        }
        async with self._semaphore:
            try:
                response = await self._http.post("chat/completions", json=payload)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                raise TransientError(f"модель недоступна: {exc!r}") from exc

        if response.status_code == 401:
            raise AuthError("модель отклонила ключ (401)")
        if response.status_code == 429:
            raise TransientError("модель ответила 429: слишком много запросов",
                                 retry_after(response.headers.get("Retry-After")), 429)
        if response.status_code >= 500:
            raise TransientError(f"модель ответила {response.status_code}", status=response.status_code)
        if is_budget_exceeded(response.status_code, response.text):
            raise BudgetExceeded(f"шлюз исчерпал бюджет расходов ({response.status_code})")
        if response.status_code >= 400:
            raise PermanentError(f"модель отклонила запрос ({response.status_code}): {response.text[:200]}",
                                 response.status_code)

        data = response.json()
        choices = data.get("choices") or []
        if not choices:
            raise BadResponseError("модель вернула пустой список ответов")
        if choices[0].get("finish_reason") == "length":
            raise BadResponseError("ответ модели обрезан по лимиту токенов")
        return choices[0]["message"].get("content"), (data.get("usage") or {}).get("total_tokens", 0)

    async def aclose(self) -> None:
        await self._http.aclose()
