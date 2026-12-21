"""Нечёткий поиск по библиотеке: исполнитель, альбом, название, номер, дата, жанр."""
from __future__ import annotations

import difflib
import re
from typing import Iterable, List, Optional, Sequence

from .models import Album, Library, SearchCriteria, SearchResult, Track
from .utils import format_duration, transcribe

_SPLIT_RE = re.compile(r"[^0-9a-zа-яё]+", re.IGNORECASE)


def _translit_only(text: str) -> str:
    out = []
    for ch in text:
        low = ch.lower()
        if "а" <= low <= "я" or low == "ё":
            out.append(transcribe(ch))
        else:
            out.append(ch)
    return "".join(out)


def norm(text: str) -> str:
    s = (text or "").lower().replace("ё", "е")
    s = _SPLIT_RE.sub(" ", s)
    return " ".join(s.split())


def _variants(text: str) -> List[str]:
    base = norm(text)
    lat = norm(_translit_only(text or ""))
    return [v for v in (base, lat) if v]


def _ratio(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _word_matches(qw: str, fw: str) -> float:
    """Совпадение одного слова запроса со словом поля: 1.0 — точное/подстрока, иначе нечёткое 0..1."""
    if qw == fw:
        return 1.0
    # Короткие слова (1–2 символа) сравниваем только точно, иначе «в» найдётся в любом слове.
    if len(qw) < 3 or len(fw) < 3:
        return 0.0
    if qw in fw or fw in qw:
        return 0.92
    return difflib.SequenceMatcher(None, qw, fw).ratio()


def _field_score(query: str, field: str) -> float:
    """Оценка совпадения запроса с одним полем: 0..1."""
    qs = _variants(query)
    fs = _variants(field)
    if not qs or not fs:
        return 0.0
    best = 0.0
    for q in qs:
        for f in fs:
            if not q or not f:
                continue
            if q == f:
                return 1.0
            if len(q) >= 2 and q in f:
                # Чем ближе длина, тем выше оценка; короткий запрос в длинном поле — ниже.
                score = 0.80 + 0.15 * (len(q) / max(len(f), 1))
                best = max(best, min(score, 0.96))
                continue
            # Совпадение по словам: каждое слово запроса должно найтись среди слов поля
            qwords = q.split()
            fwords = f.split()
            word_scores: List[float] = []
            for qw in qwords:
                ws = max((_word_matches(qw, fw) for fw in fwords), default=0.0)
                word_scores.append(ws)
            if word_scores and min(word_scores) >= 0.72:
                # Небольшой штраф за опечатки, но не ниже 0.75
                best = max(best, max(0.82, 0.75 + 0.1 * sum(word_scores) / len(word_scores)))
                continue
            r = difflib.SequenceMatcher(None, q, f).ratio()
            if len(q) >= 5:
                # Опечатка в начале/середине длинного поля: сравниваем со скользящим окном
                L = min(len(f), len(q))
                for i in range(0, max(0, len(f) - L + 1)):
                    sub = f[i:i + L]
                    r = max(r, difflib.SequenceMatcher(None, q, sub).ratio())
            best = max(best, r)
    return best


def _multi_query_score(query: str, fields: Sequence[str]) -> float:
    """Свободный запрос: каждое слово должно найтись хотя бы в одном из полей."""
    q = norm(query)
    if not q:
        return 0.0
    words = q.split()
    joined = " ".join(fields)
    # Быстрый путь: вся строка целиком
    whole = max((_field_score(" ".join(words), f) for f in fields if f), default=0.0)
    # Пословная оценка
    word_scores = []
    for w in words:
        s = max((_field_score(w, f) for f in fields if f), default=0.0)
        word_scores.append(s)
    if not word_scores:
        return whole
    avg = sum(word_scores) / len(word_scores)
    lowest = min(word_scores)
    # Если хотя бы одно слово совсем не найдено — это не совпадение
    if lowest < 0.62:
        return 0.0
    # Бонус, если все слова идут подряд в одном поле
    return max(whole, 0.55 * avg + 0.45 * lowest)


def _numeric_match(query: str, value: int) -> float:
    q = query.strip()
    if not q:
        return 1.0
    if value <= 0:
        return 0.0
    if q.isdigit():
        return 1.0 if int(q) == value else 0.0
    m = re.search(r"\d+", q)
    if m and int(m.group(0)) == value:
        return 0.9
    return 0.0


def _check_fields(criteria_fields: dict, item_fields: dict, weights: dict,
                  use_fields: Sequence[str]) -> Optional[float]:
    """AND-фильтр по явно заданным полям. None — не прошло."""
    total = 0.0
    wsum = 0.0
    for name in use_fields:
        raw = (criteria_fields.get(name) or "").strip()
        if not raw:
            continue
        w = weights.get(name, 1.0)
        if name == "track":
            value = item_fields.get("_track_number", 0)
            s = _numeric_match(raw, int(value or 0))
        elif name == "disc":
            value = item_fields.get("_disc_number", 1)
            s = _numeric_match(raw, int(value or 0))
        elif name == "year":
            value = item_fields.get("year") or ""
            if raw == value:
                s = 1.0
            elif raw and value and raw in value:
                s = 0.9
            else:
                s = _field_score(raw, value)
        else:
            s = _field_score(raw, item_fields.get(name) or "")
        if s < 0.62:
            return None
        total += w * s
        wsum += w
    return (total / wsum) if wsum else 0.0


def search_library(library: Library, criteria: SearchCriteria,
                   limit: Optional[int] = None) -> List[SearchResult]:
    """Поиск по библиотеке. По умолчанию возвращаются ВСЕ найденные альбомы/треки (limit=None)."""
    results: List[SearchResult] = []
    mode = criteria.mode if criteria.mode in ("album", "song") else "album"

    if mode == "album":
        fields_order = ("artist", "album", "genre", "year")
        weights = {"artist": 1.15, "album": 1.25, "genre": 0.8, "year": 0.7}
        cfields = {"artist": criteria.artist, "album": criteria.album,
                   "genre": criteria.genre, "year": criteria.year}
        for al in library.albums:
            fields = {"artist": al.artist, "album": al.title, "genre": al.genre, "year": al.year}
            explicit = _check_fields(cfields, fields, weights, fields_order)
            if explicit is None:
                continue
            qscore = 0.0
            if criteria.query.strip():
                qscore = _multi_query_score(criteria.query, [al.artist, al.title, al.genre, al.year])
                if qscore <= 0.0:
                    continue
            if not criteria.is_empty() and explicit == 0.0 and qscore == 0.0:
                continue
            if criteria.is_empty():
                score = 0.0
            else:
                if explicit and qscore:
                    score = 0.6 * explicit + 0.4 * qscore
                else:
                    score = explicit or qscore
            meta = (f"{len(al.tracks)} трек(ов) • {format_duration(al.duration)} • "
                    f"{al.quality_summary}" + (f" • {al.year}" if al.year else "") +
                    (f" • {al.genre}" if al.genre else ""))
            results.append(SearchResult(kind="album", title=al.title, subtitle=al.artist,
                                        meta=meta, score=float(score), album=al, tracks=list(al.tracks)))
    else:
        use_fields = ("title", "artist", "album", "genre", "year", "disc", "track")
        weights = {"title": 1.4, "artist": 1.0, "album": 0.9, "genre": 0.7, "year": 0.6,
                   "disc": 0.4, "track": 0.5}
        cfields = {"title": criteria.title, "artist": criteria.artist, "album": criteria.album,
                   "genre": criteria.genre, "year": criteria.year, "disc": criteria.disc,
                   "track": criteria.track}
        for al in library.albums:
            for t in al.tracks:
                fields = {
                    "title": t.title, "artist": t.display_artist, "album": al.title,
                    "genre": t.genre or al.genre, "year": t.year or al.year,
                    "_track_number": t.track_number, "_disc_number": t.disc_number or 1,
                }
                explicit = _check_fields(cfields, fields, weights, use_fields)
                if explicit is None:
                    continue
                qscore = 0.0
                if criteria.query.strip():
                    qscore = _multi_query_score(criteria.query, [t.title, t.display_artist, al.title, t.genre, t.year or al.year])
                    if qscore <= 0.0:
                        continue
                if criteria.is_empty():
                    score = 0.0
                elif explicit and qscore:
                    score = 0.55 * explicit + 0.45 * qscore
                else:
                    score = explicit or qscore
                meta = (f"{t.number_label} • {format_duration(t.duration)} • {t.source.label} • "
                        f"{al.title}")
                results.append(SearchResult(kind="song", title=t.title, subtitle=t.display_artist,
                                            meta=meta, score=float(score), album=al, track=t, tracks=[t]))

    if criteria.is_empty():
        # Без запроса: сначала альбомы/треки в естественном порядке
        results.sort(key=lambda r: (r.kind != "album", r.subtitle.casefold(), r.title.casefold(),
                                    r.track.track_number if r.track else 0))
    else:
        results.sort(key=lambda r: (-r.score, r.subtitle.casefold(), r.title.casefold(),
                                    r.track.track_number if r.track else 0))
    return results if limit is None or limit < 0 else results[:limit]
