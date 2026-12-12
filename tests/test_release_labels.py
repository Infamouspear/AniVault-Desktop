import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from anime_hub.parser import parse_title,classify_file,release_alias
from anime_hub.metadata import AniListClient,evaluate_candidate,candidate_seasons,search_variants
from anime_hub.organization import local_title
from anime_hub.episode_identity import display_episode
from anime_hub.database import Database
from anime_hub.scanner import scan,scan_release


@pytest.mark.parametrize('name,expected',[
    ('DearS (R2DVD 768x576 x264 Hi10p FLAC Chap)','DearS'),
    ('[DBD-Raws][亲爱一族][01-13TV全集][美版][1080P][BDRip][HEVC-10bit][FLACx2]','亲爱一族'),
    ('[DBD-Raws][DearS][1080P][BDRip]','DearS'),
    ('[Group][Complete][DearS][1080P]','DearS'),
    ('Girly Air Force (2019) S01 (BD Remux 1080p H264 8bit FLAC) [Japanese]-pcela','Girly Air Force'),
])
def test_release_title_is_not_technical_tags_or_entire_raw_folder(name,expected):
    assert parse_title(name).title==expected


def test_structural_child_retains_parent_alternate_name():
    parent='[Tenrai-Sensei] Ah! My Goddess! (Aa! Megami-Sama) S1+S2+Movie+OVAs [BD][1080p]'
    parsed=parse_title('Season 2',(parent,))
    assert parsed.title=='Aa! Megami-Sama' and parsed.alternate_title=='Ah! My Goddess!'
    assert parsed.season==2 and parsed.season_explicit
    row=dict(title=parsed.title,parsed_search_title=parsed.title,root_path=str(Path(parent)/'Season 2'),source_folder_name='Season 2',metadata_json='{}')
    assert local_title(row)=='Aa! Megami-Sama · Season 2'


def test_local_part_labels_survive_without_online_metadata():
    row=dict(title='Attack On Titan',root_path='Anime/[Anime Time] Attack On Titan (Season 4 Part 3)',source_folder_name='[Anime Time] Attack On Titan (Season 4 Part 3)',metadata_json='{}')
    assert local_title(row)=='Attack On Titan · Season 4 · Part 3'
    assert local_title(row,{'title':{'english':'Official catalog title'}})=='Official catalog title'


def test_unmatched_edition_keeps_anime_name_instead_of_technical_folder_label():
    row=dict(title='DearS',parsed_search_title='DearS',root_path='Anime/DearS (2004)/US Blu-ray (1080p)',source_folder_name='US Blu-ray (1080p)',metadata_json='{}')
    assert local_title(row)=='DearS'


@pytest.mark.parametrize('name,start,end',[
    ('[Anime Time] Attack On Titan - 88-91.mkv',88,91),
    ('[Anime Time] Attack On Titan - 92-96.mkv',92,96),
    ('Show_-_01v2_(DVD_480p).mkv',1,None),
    ('[DBD-Raws][DearS][01][1080P][HEVC-10bit].mkv',1,None),
    ('Show E01-E04.mkv',1,4),
    ('Show_S02E03.mkv',3,None),
])
def test_episode_identifiers_keep_ranges_and_ignore_encode_numbers(name,start,end):
    parsed=classify_file(Path(name),4,release_root=Path('.'))
    assert (parsed.kind,parsed.episode,parsed.episode_end)==('episode',start,end)
    if end:assert display_episode({'episode':start,'episode_end':end,'episode_label':None})==f'{start}–{end}'


def test_filename_alias_requires_consensus_and_ignores_generic_episode_names(tmp_path):
    files=[tmp_path/f'[DBD-Raws][DearS][{n:02}][1080P].mkv' for n in range(1,14)]
    assert release_alias(files,tmp_path)=='DearS'
    assert release_alias([tmp_path/f'Artwork {n:03}.jpg' for n in range(100)]+files,tmp_path)=='DearS'
    assert release_alias([tmp_path/'Episode 01.mkv',tmp_path/'Episode 02.mkv'],tmp_path) is None
    assert release_alias([tmp_path/'One Show - 01.mkv',tmp_path/'Other Show - 02.mkv'],tmp_path) is None


def candidate(identifier,title,season=4,part=None):
    return dict(id=identifier,title={'english':title},synonyms=[f'Franchise Season {season}'+(f' Part {part}' if part else '')],format='TV',episodes=12)


def test_implicit_part_one_does_not_relax_conflicting_season_or_later_parts():
    first=candidate(10,'Franchise Final Season')
    assert evaluate_candidate('Franchise',first,season=4,part=1)['eligible']
    assert not evaluate_candidate('Franchise',first,season=3,part=1)['eligible']
    assert not evaluate_candidate('Franchise',first,season=4,part=2)['eligible']
    assert not evaluate_candidate('Franchise',candidate(11,'Franchise Part 2',part=2),season=4,part=1)['eligible']


def test_season_part_search_refines_crowded_first_page_with_bounded_requests():
    assert search_variants('',season=2)==[]
    searches=[]
    class Scheduler:
        def request(self,query,variables,**kwargs):
            searches.append(variables['search'])
            items=[candidate(10,'Franchise Final Season')]
            if 'Season 4 Part 2' in variables['search']:items.append(candidate(11,'Franchise Final Season Part 2',part=2))
            return SimpleNamespace(payload={'data':{'Page':{'media':items}}},status=200,requests=1,cached=False,retries=0,rate_limited=False)
    report=AniListClient(scheduler=Scheduler()).lookup('Franchise',4,local_episode_count=12,detected_format='SERIES',detected_part=2)
    assert report.selected['id']==11
    assert searches==['Franchise','Franchise Season 4 Part 2']


def test_explicit_sequel_name_is_used_when_numbered_query_misses_catalog_title():
    searches=[];first=candidate(10,'Franchise Final Season')
    first['relations']={'edges':[{'relationType':'SEQUEL','node':{'id':11,'type':'ANIME','format':'TV','isAdult':False,'title':{'english':'Franchise Final Season Part 2'}}}]}
    class Scheduler:
        def request(self,query,variables,**kwargs):
            searches.append(variables['search']);items=[first]
            if variables['search']=='Franchise Final Season Part 2':items.append(candidate(11,'Franchise Final Season Part 2',part=2))
            return SimpleNamespace(payload={'data':{'Page':{'media':items}}},status=200,requests=1,cached=False,retries=0,rate_limited=False)
    report=AniListClient(scheduler=Scheduler()).lookup('Franchise',4,local_episode_count=12,detected_format='SERIES',detected_part=2)
    assert report.selected['id']==11 and searches==['Franchise','Franchise Final Season Part 2']


def test_related_lookup_does_not_search_other_privacy_scopes():
    searches=[];first=candidate(10,'Franchise Final Season')
    first['relations']={'edges':[{'relationType':'SEQUEL','node':{'id':11,'type':'ANIME','format':'TV','isAdult':True,'title':{'english':'Private sequel Part 2'}}}]}
    class Scheduler:
        def request(self,query,variables,**kwargs):
            searches.append(variables['search'])
            return SimpleNamespace(payload={'data':{'Page':{'media':[first]}}},status=200,requests=0,cached=True,retries=0,rate_limited=False)
    report=AniListClient(scheduler=Scheduler()).lookup('Franchise',4,detected_format='SERIES',detected_part=2)
    assert not report.selected and not any('Private sequel' in v for v in searches)


def test_pack_does_not_borrow_a_single_specials_metadata():
    special=dict(id=1,title={'english':'Franchise Season 4 Part 3'},format='SPECIAL',episodes=1)
    assert not evaluate_candidate('Franchise',special,season=4,part=3,count=2)['eligible']


def test_unicode_exact_titles_and_tv_disambiguators_are_title_evidence():
    native=dict(id=1,title={'native':'亲爱一族'},format='TV')
    assert evaluate_candidate('亲爱一族',native)['score']==1
    assert not evaluate_candidate('其他作品',native)['eligible']
    tv=dict(id=2,title={'romaji':'Aa! Megami-sama! (TV)'},format='TV',episodes=24)
    assert evaluate_candidate('Aa! Megami-Sama',tv,season=1,count=26,format_hint='SERIES')['score']==1


def test_subtitled_seasons_use_explicit_prequel_order_not_title_guesses():
    root=dict(id=1,title={'english':'Franchise (TV)'},format='TV',relations={'edges':[]})
    second=dict(id=2,title={'english':'Franchise: Wings of Tomorrow'},format='TV',relations={'edges':[{'relationType':'PREQUEL','node':{'id':1,'type':'ANIME','format':'TV'}}]})
    split=dict(id=3,title={'english':'Franchise Part 2'},format='TV',relations={'edges':[{'relationType':'PREQUEL','node':{'id':1,'type':'ANIME','format':'TV'}}]})
    seasons=candidate_seasons([root,second,split]);assert seasons=={1:1,2:2,3:1}
    assert evaluate_candidate('Franchise',second,season=2,format_hint='SERIES',season_context=seasons)['eligible']
    assert not evaluate_candidate('Franchise',second,season=1,format_hint='SERIES',season_context=seasons)['eligible']
    assert candidate_seasons([second])[2] is None


def test_special_interlude_does_not_increment_season_order():
    base=dict(id=1,title={'english':'Franchise'},format='TV')
    interlude=dict(id=2,title={'english':'Franchise bonus'},format='OVA',relations={'edges':[{'relationType':'PREQUEL','node':{'id':1,'format':'TV'}}]})
    sequel=dict(id=3,title={'english':'Franchise Next'},format='TV',relations={'edges':[{'relationType':'PREQUEL','node':{'id':2,'format':'OVA'}}]})
    assert candidate_seasons([base,interlude,sequel])[3]==2
    assert candidate_seasons([interlude,sequel])[3] is None


def test_backstory_ova_does_not_turn_exact_first_tv_title_into_unknown_season():
    base=dict(id=1,title={'english':'Franchise (TV)'},format='TV',relations={'edges':[{'relationType':'PREQUEL','node':{'id':2,'format':'OVA'}}]})
    backstory=dict(id=2,title={'english':'Franchise origin'},format='OVA',relations={'edges':[{'relationType':'PREQUEL','node':{'id':1,'format':'TV'}}]})
    assert candidate_seasons([base,backstory],'Franchise')[1]==1


def test_rescan_recovers_filename_aliases_and_preserves_local_file_state(tmp_path):
    root=tmp_path/'Anime';folder=root/'[DBD-Raws][亲爱一族][01-13TV全集][1080P][BDRip]';folder.mkdir(parents=True)
    for n in range(1,14):(folder/f'[DBD-Raws][DearS][{n:02}][1080P].mkv').write_bytes(b'media')
    db=Database(tmp_path/'vault.db');scan(root,db,match_online=False)
    row=db.anime_list()[0];aid=row['id'];files=[(r['id'],r['path']) for r in db.media(aid)]
    assert row['title']=='亲爱一族' and row['alt_title']=='DearS' and row['episode_count']==13
    db.set_watched(files[0][0],True);db.set_resume_position(files[1][0],42000)
    scan(root,db,match_online=False)
    assert [(r['id'],r['path']) for r in db.media(aid)]==files
    scan_release(folder,db)
    assert db.anime(aid)['title']=='亲爱一族'
    assert db.media_by_id(files[0][0])['watched'] and db.media_by_id(files[1][0])['resume_position_ms']==42000
    payload=json.loads(db.connection.execute("SELECT payload FROM metadata_jobs WHERE anime_id=? AND operation='identify'",(aid,)).fetchone()[0])
    assert payload['alternates']==['DearS']
    db.connection.close()
