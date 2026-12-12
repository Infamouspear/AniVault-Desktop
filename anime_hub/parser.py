from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

VIDEO_EXTS = {".mkv", ".mp4", ".avi", ".webm", ".m4v", ".mov", ".mpg", ".mpeg", ".ts", ".m2ts"}
AUDIO_EXTS = {".mp3", ".flac", ".wav", ".m4a", ".aac", ".ogg"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
CATEGORY_NAMES = {"airing", "finished", "movies", "unwatched", "watching"}

SPECIAL_WORDS = re.compile(
    r"\b(ova|oad|ona|specials?|sp(?:ecial)?s?|recap|ncop|nced|creditless|"
    r"clean\s+(?:opening|ending)|bonus|trailer|pv|cm)\b", re.I
)
SPECIAL_CODE = re.compile(
    r"(?<![A-Za-z0-9])(?:(?:S\d{1,2})?SP\d*|NC(?:OP|ED)(?:v\d+)?|"
    r"(?:CREDITLESS|CLEAN)[ ._-]*(?:OP|ED|OPENING|ENDING))(?![A-Za-z])", re.I
)
EXTRA_DIR_WORDS = re.compile(
    r"\b(extras?|specials?|scans?|artwork|booklets?|audio\s*cd|drama\s*cd|ost)\b", re.I
)

EXTRA_FOLDERS = {
    "opening": r"(?:nc|ncop|op|openings?)(?: \d+)?",
    "ending": r"(?:nced|ed|endings?)(?: \d+)?",
    "credits": r"(?:op (?:and )?ed|openings? (?:and )?endings?|creditless)",
    "trailer": r"(?:pvs?|cms?|trailers?|previews?|promos?)(?: \d+)?",
    "menu": r"(?:bd |dvd )?menus?",
    "bonus": r"(?:cds?|live actions?|bonus(?: content| features?)?|extras?|samples?|audio cds?|drama cds?|osts?|scans?|artworks?|booklets?)",
    "special": r"(?:specials?|sps?)(?: \d+)?",
    "ova": r"(?:ovas?|oads?)(?: \d+)?",
}
PACK_EXTRAS = re.compile(
    r"\s*(?:\+\s*|,\s*)(?:ovas?|oads?|specials?|sps?|extras?)"
    r"(?:\s*(?:\++|,)\s*(?:ovas?|oads?|specials?|sps?|extras?))*\s*$", re.I
)


def extra_folder_kind(name: str) -> str | None:
    cleaned = re.sub(r"[^a-z0-9]+", " ", name.casefold().replace("&", " and ")).strip()
    return next((kind for kind, pattern in EXTRA_FOLDERS.items() if re.fullmatch(pattern, cleaned)), None)


NOISE_TOKEN = re.compile(
    r"\[(?:\d{3,4}p|(?:hevc|avc|x26[45]|h\.?26[45])(?:[^\]]*)?|10\s*bit|8\s*bit|"
    r"dual[- ]?audio|multi[- ]?subs?|eng[- ]?subs?|bd(?:rip)?|blu[- ]?ray|web(?:-?dl|rip)?|"
    r"aac(?:[^\]]*)?|flac(?:[^\]]*)?|[0-9a-f]{8})\]", re.I
)
RELEASE_METADATA = re.compile(
    r"\b(?:2160[pi]|1080[pi]|720[pi]|576[pi]|480[pi]|(?:R[12])?DVD(?:rip)?|blu[- ]?ray|b[dr](?:rip)?|web(?:[- .]?dl|rip)?|remux|"
    r"hevc|avc|x26[45]|h\.?26[45]|hi10p?|8\s*bit|10\s*bit|flac|aac|opus|ac-?3|e-?ac-?3|"
    r"dual[- ]?audio|multi[- ]?subs?|multi[- ]?audio|eng[- ]?subs?|ddp?\s*\d(?:\.\d)?|"
    r"proper|repack)\b", re.I
)
HASH_TOKEN = re.compile(r"(?:\[|\b)[0-9a-f]{8,40}(?:\]|\b)", re.I)
EPISODE_RANGE_PAREN = re.compile(r"\(\s*\d{1,4}\s*[-–—]\s*\d{1,4}\s*\)")
YEAR_PAREN = re.compile(r"\(\s*(?:19|20)\d{2}\s*\)")
REVISION_TOKEN = re.compile(r"\bv\d+\b", re.I)
DESCRIPTOR_PAREN = re.compile(
    r"\b(?:complete(?:\s+(?:series|season|movies?))?|series\s*\+\s*movies?|batch|"
    r"uncensored|multi(?:ple)?\s+subs?|dual\s+audio|collection|episodes?\s*\d*)\b", re.I
)
TRAILING_DESCRIPTOR = re.compile(
    r"(?:\s*[-–—:]?\s*)\b(?:complete(?:\s+(?:series|collection|edition))?|batch)\b\s*$", re.I
)
GROUP_PREFIX = re.compile(r"^\s*\[([^\]]+)\]\s*")
SEASON_RE = re.compile(r"(?<![A-Za-z0-9])\(?(?:season|s)\s*0*(\d+)(?:\s*(?:pt|part)\s*0*(\d+))?\)?", re.I)
ROMAN_SEASONS={'II':2,'III':3,'IV':4,'V':5,'VI':6,'VII':7,'VIII':8,'IX':9}

def ordinal_season(value):
    ordinal=re.search(r'(?i)\b([1-9])(?:st|nd|rd|th)\s+(?:season|semester)\b',value)
    if ordinal:return int(ordinal[1]),ordinal.span()
    roman=re.search(r'(?i)(?:\bseason\s+|\s)(II|III|IV|V|VI|VII|VIII|IX)(?=\s*(?:\((?:second|third|final)\))?\s*(?:\[|$))',value)
    if roman:return ROMAN_SEASONS[roman[1].upper()],roman.span()
    return None,None
EPISODE_PATTERNS = (
    re.compile(r"\bS(\d{1,2})E(\d{1,4})(?:v\d+)?\b", re.I),
    re.compile(r"\b(?:Episode|Ep)\s*0*(\d{1,4})(?:v\d+)?\b", re.I),
    re.compile(r"(?:^|\s)-\s*0*(\d{1,4})(?:v\d+)?(?:\s|$)", re.I),
)


@dataclass(slots=True)
class ParsedTitle:
    title: str
    alternate_title: str = ""
    release_group: str = ""
    season: int = 1
    part: int | None = None
    year: int | None = None
    season_explicit: bool = False
    format_hint: str | None = None


@dataclass(slots=True)
class ParsedFile:
    path: Path
    kind: str
    season: int | None = None
    episode: int | None = None
    reason: str = ""
    episode_end: int | None = None
    episode_label: str | None = None


def _tidy(value: str) -> str:
    bracket_titles=[m.group(1) for m in re.finditer(r'\[([^\]]+)\]',value)
                    if not RELEASE_METADATA.search(m.group(1)) and not DESCRIPTOR_PAREN.search(m.group(1)) and not re.fullmatch(r'[0-9vV .+\-–—]+|(?:19|20)\d{2}',m.group(1))]
    for match in list(re.finditer(r'\([^()]*\)',value)):
        if RELEASE_METADATA.search(match[0]):
            if value[:match.start()].strip():value=value[:match.start()];break
            value=value[match.end():];break
    value=re.sub(r'(?i)\bS\d+(?:\s*\+\s*(?:S\d+|movies?|ovas?|oads?|specials?|extras?))+',' ',value)
    value = NOISE_TOKEN.sub(" ", value)
    value = HASH_TOKEN.sub(" ", value)
    value = EPISODE_RANGE_PAREN.sub(" ", value)
    value = YEAR_PAREN.sub(" ", value)
    value = REVISION_TOKEN.sub(" ", value)
    value = re.sub(r"\(([^()]*)\)",
                   lambda match: " " if DESCRIPTOR_PAREN.search(match.group(1)) else match.group(0), value)
    value = re.sub(r"\[[^\]]+\]", " ", value)
    value = SEASON_RE.sub(" ", value)
    # Release metadata normally begins a trailing technical suffix. Truncating
    # at its first token also removes channel layouts and release-group tails.
    technical = RELEASE_METADATA.search(value)
    if technical:
        value = value[:technical.start()]
    value = re.sub(r"[_\.]+", " ", value)
    value = re.sub(r"\s+", " ", value)
    value = TRAILING_DESCRIPTOR.sub(" ", value)
    value=value.strip(" -–—()[]")
    return value or (bracket_titles[0].strip() if bracket_titles else '')


STRUCTURAL_FOLDER = re.compile(
    r"^(?:(?:\d{1,4})\s*[-–—]\s*(?:\d{1,4})|(?:19|20)\d{2}|"
    r"(?:season|series|part|cour)\s*\d+(?:\s*(?:part|pt)\s*\d+)?|s\d{1,2}|"
    r"ovas?|oads?|movies?|episodes?|eps?|extras?|specials?|sps?|scans?|artworks?|booklets?|"
    r"audio\s*cds?|drama\s*cds?|osts?|bonus(?:\s*content)?)$", re.I
)


def is_structural_folder(name: str) -> bool:
    cleaned = re.sub(r"[\[\](){}]", "", name).strip(" ._-")
    return not cleaned or bool(STRUCTURAL_FOLDER.fullmatch(cleaned)) or bool(extra_folder_kind(cleaned))


def is_meaningful_title(value: str) -> bool:
    cleaned = value.strip()
    return bool(cleaned and not is_structural_folder(cleaned) and any(c.isalnum() for c in cleaned))


def parse_title(folder_name: str, parent_names: tuple[str, ...] = ()) -> ParsedTitle:
    raw = folder_name.replace("\n", " ")
    group = ""
    prefix = GROUP_PREFIX.match(raw)
    if prefix:
        group = prefix.group(1).strip()
        raw = raw[prefix.end():]

    raw = PACK_EXTRAS.sub("", raw).rstrip(" +,")
    season_match = SEASON_RE.search(raw)
    ordinal,span=ordinal_season(raw)
    season = int(season_match.group(1)) if season_match else ordinal or 1
    part = int(season_match.group(2)) if season_match and season_match.group(2) else None
    part_match=re.search(r'\b(?:part|cour|pt)\s*0*(\d+)',raw,re.I)
    if part_match:part=int(part_match.group(1))
    year_match = re.search(r"(?:\(|\b)((?:19|20)\d{2})(?:\)|\b)", raw)
    year = int(year_match.group(1)) if year_match else None

    # English names in release folders commonly appear in the parenthetical
    # immediately before the season marker. Exclude technical/small parentheses.
    candidates = []
    for match in re.finditer(r"\(([^()]+)\)", raw):
        text = match.group(1).strip()
        if (not SEASON_RE.search(text) and len(text) > 3
                and not RELEASE_METADATA.search(text)
                and not DESCRIPTOR_PAREN.search(text)
                and not re.fullmatch(r"(?:19|20)\d{2}|\d{1,4}\s*[-–—]\s*\d{1,4}", text)):
            candidates.append(text)
    english = candidates[-1] if candidates else ""
    before_english = raw.split(f"({english})", 1)[0] if english else raw
    alternate = _tidy(before_english)
    title = _tidy(english) if english else alternate
    if ordinal and span and not english:
        title=_tidy(raw[:span[0]]+raw[span[1]:])
    # Complete-season bundles sometimes have a mismatched closing bracket.
    # These are release descriptors, never part of the show search title.
    title=re.sub(r'(?i)\s*[([]\s*season\s*\d+\s*\+.*$', '',title).strip(' -')
    title=PACK_EXTRAS.sub('',title).strip(' +,')
    if not is_meaningful_title(title):
        cleaned_parents = [parse_title(name) for name in parent_names if not is_structural_folder(name)]
        inherited=next((p for p in cleaned_parents if is_meaningful_title(p.title)),None)
        title=inherited.title if inherited else ''
        if inherited:alternate=inherited.alternate_title;english=bool(alternate)
    if not is_meaningful_title(title):
        title = next((name.strip() for name in parent_names if is_meaningful_title(name)), "")
    if not is_meaningful_title(title) and is_meaningful_title(folder_name):
        title = folder_name.strip()
    if not title.strip():
        title = "Unknown Anime"
    hint_raw=re.sub(r'\([^)]*(?:complete|series|s\d+\s*-)[^)]*\)', '', raw, flags=re.I)
    if season_match and re.search(r'(?i)\+\s*(?:OVA|special|extra)',raw):hint_raw=re.split(r'\+',hint_raw)[0]
    hint='MOVIE' if re.search(r'\bmovies?\b',hint_raw,re.I) else 'OVA' if re.search(r'\b(?:ova|oad)s?\b',hint_raw,re.I) else 'SPECIAL' if re.search(r'\b(?:specials?|sps?)\b',hint_raw,re.I) else None
    from .episode_identity import PICTURE_DRAMA
    if PICTURE_DRAMA.search(raw):hint='PICTURE_DRAMA'
    if hint and is_structural_folder(folder_name) and title!='Unknown Anime':title+=' '+('OVAs' if hint=='OVA' else 'Movies' if hint=='MOVIE' else 'Specials')
    return ParsedTitle(title=title, alternate_title=alternate if english else "",
                       release_group=group, season=season, part=part, year=year,
                       season_explicit=season_match is not None or ordinal is not None, format_hint=hint)


def filename_title(stem):
    """Release-title evidence before an episode token, not an episode's subtitle."""
    stem=stem.replace('_',' ')
    cut=re.search(r'(?i)(?:\bS\d+E\d+|\b(?:episode|ep|OVA|OAD)\s*\d+|(?:\s-\s*|\[)\d{1,4}(?:v\d+)?(?=[\]\s.~-]|$))',stem)
    if not cut:return None
    prefix=stem[:cut.start()].strip(' -.')
    if not prefix:return None
    parsed=parse_title(prefix)
    return parsed.title if parsed.title!='Unknown Anime' and is_meaningful_title(parsed.title) else None


def release_alias(files,root):
    """Bounded filename consensus; generic numbered files are never title evidence."""
    from collections import Counter
    titles=[]
    eligible=(p for p in files if p.suffix.lower() in VIDEO_EXTS and not any(extra_folder_kind(n) for n in p.relative_to(root).parts[:-1]))
    for path in sorted(eligible,key=str)[:64]:
        value=filename_title(path.stem)
        if value:titles.append(value)
    if not titles:return None
    counts=Counter(v.casefold() for v in titles);best,count=counts.most_common(1)[0]
    return next(v for v in titles if v.casefold()==best) if count>=2 and count/len(titles)>=.8 else None


def classify_file(path: Path, release_season: int = 1, *, release_root: Path | None = None) -> ParsedFile:
    stem=path.stem.replace('_',' ')
    suffix = path.suffix.lower()
    parents = (path.relative_to(release_root).parts[:-1] if release_root is not None
               else tuple(parent.name for parent in reversed(path.parents)))
    folder_kind = next((kind for name in reversed(parents) if (kind := extra_folder_kind(name))), None)

    if suffix in IMAGE_EXTS:
        return ParsedFile(path, "artwork", reason="image extension")
    if suffix in AUDIO_EXTS:
        return ParsedFile(path, "audio", reason="audio extension")
    if suffix not in VIDEO_EXTS:
        return ParsedFile(path, "other", reason="unsupported/non-media extension")
    if folder_kind:
        kind = folder_kind
        if release_root is None:
            kind = "special"
        return ParsedFile(path, kind, reason=f"{folder_kind} folder relative to release")
    if re.match(r'(?i)^(?:OP|ED|NCOP|NCED)(?:\d+)?(?:[ ._-]|$)', stem):
        return ParsedFile(path, 'special', reason='opening/ending or credit sequence')
    if release_root is not None and re.search(
        r"(?<![a-z0-9])(?:trailers?|previews?|pv\d*|cm\d*|samples?|creditless|bonus|menus?)(?![a-z0-9])",
        stem, re.I,
    ):
        return ParsedFile(path, "special", reason="explicit bonus or promotional marker")
    from .episode_identity import source_label
    label=source_label(stem)
    if label is not None and ('.' in label or re.search(r'(?i)\b(?:stage|turn)\s',stem)) and not SPECIAL_CODE.search(stem):
        numbered_season=re.search(r'(?i)\bS([0-9]+)E',stem)
        exact_season=int(numbered_season.group(1)) if numbered_season else release_season
        return ParsedFile(path,'episode',exact_season,None,'exact source episode identifier',episode_label=label) if '.' in label else ParsedFile(path,'episode',release_season,int(label),'explicit episode identifier',episode_label=label)
    episode_match=EPISODE_PATTERNS[0].search(stem)
    if episode_match and not SPECIAL_CODE.search(stem):
        end=re.match(r'[-~+]E?(\d{1,4})',stem[episode_match.end():],re.I)
        return ParsedFile(path,'episode',int(episode_match.group(1)),int(episode_match.group(2)),'SxxExx pattern',int(end.group(1)) if end else None)
    if SPECIAL_CODE.search(stem) or SPECIAL_WORDS.search(stem):
        return ParsedFile(path, "special", reason="recognized special marker in name")

    path_season = release_season
    for name in reversed(parents):
        season_match = SEASON_RE.fullmatch(name.strip())
        if season_match:
            path_season = int(season_match.group(1))
            break

    match = EPISODE_PATTERNS[0].search(stem)
    if match:
        return ParsedFile(path, "episode", int(match.group(1)), int(match.group(2)), "SxxExx pattern")
    packed=re.search(r'(?i)(?:\s-\s*|\bE)(\d{1,4})\s*[-–—~+]\s*E?(\d{1,4})(?=\s|\[|\(|$)',stem)
    if packed and int(packed[2])>int(packed[1]):
        return ParsedFile(path,'episode',path_season,int(packed[1]),'explicit episode range',int(packed[2]))
    bracketed=list(re.finditer(r'\[(\d{1,3})(?:v\d+)?(?:[-–—~](\d{1,3}))?\]',stem,re.I))
    if len(bracketed)==1 and int(bracketed[0][1]) not in {264,265,480,720}:
        found=bracketed[0];last=int(found[2]) if found[2] else None
        if last is None or last>int(found[1]):return ParsedFile(path,'episode',path_season,int(found[1]),'bracketed episode identifier',last)
    explicit_e = re.search(r"(?:^|[\s._-])E0*(\d{1,4})(?:v\d+)?(?=[\s._\[\]()-]|$)", stem, re.I)
    if explicit_e:
        return ParsedFile(path, "episode", path_season, int(explicit_e.group(1)), "explicit Exx pattern")
    for pattern in EPISODE_PATTERNS[1:]:
        match = pattern.search(stem)
        if match:
            return ParsedFile(path, "episode", path_season, int(match.group(1)), "explicit episode-number pattern")

    # Real releases often use just "Title 01". Ignore technical/year numbers,
    # then prefer the final plausible 1-3 digit token.
    number_source = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", stem)
    number_source = re.sub(r"(?<=\d)v\d+\b", "", number_source, flags=re.I)
    plausible = [int(value) for value in re.findall(r"(?<![A-Za-z0-9])0*(\d{1,3})(?![A-Za-z0-9])", number_source)
                 if int(value) not in {264, 265, 480, 720}]
    if plausible:
        return ParsedFile(path, "episode", path_season, plausible[-1], "bare numbered-video fallback")
    if release_season == 0:
        return ParsedFile(path, "movie", reason="movie-category fallback")
    return ParsedFile(path, "other", reason="ambiguous unnumbered video; no episode evidence")


def contains_media(folder: Path) -> bool:
    """Anime sources require playable video; supporting assets stay with a release.

    Manga image discovery is deliberately independent of this predicate.
    """
    try:
        return any(p.is_file() and p.suffix.lower() in VIDEO_EXTS
                   for p in folder.rglob("*"))
    except OSError:
        return False


def direct_release_folders(container: Path) -> list[Path]:
    """Return likely release roots without treating a multi-release container as one show."""
    children = [p for p in container.iterdir() if p.is_dir()]
    releases = []
    for child in children:
        if contains_media(child):
            releases.append(child)
    return releases
