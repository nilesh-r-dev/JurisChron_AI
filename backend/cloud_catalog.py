"""Central statute catalogue for exact, unambiguous section/rule retrieval.

The catalogue is derived from India Code public ACT records. It identifies
sources, not whether a statute or a provision is presently in force.
"""
import json
import re
from pathlib import Path

def normalize(value):
    return re.sub(r'[^a-z0-9]+',' ',str(value).casefold()).strip()

CATALOG=json.loads(Path(__file__).with_name('india_code_catalog.json').read_text(encoding='utf-8'))
ALIASES={alias:key for key,rec in CATALOG.items() for alias in rec['aliases']}
# Longest match wins. A single boundary-aware compiled expression avoids
# scanning hundreds of individual regexes on every chat request.
MATCHER=re.compile(r'(?<!\w)(?:'+'|'.join(re.escape(a) for a in sorted(ALIASES,key=lambda a:(-len(a),a)))+r')(?!\w)')
def matches(question):
    return [(ALIASES[m.group()],m.group()) for m in MATCHER.finditer(normalize(question))]
def pattern(key):
    return '|'.join(r'[^\w]+'.join(map(re.escape,a.split())) for a in sorted(CATALOG[key]['aliases'],key=lambda a:(-len(a),a)))
def label(key):
    return 'Article' if key=='Constitution' else CATALOG.get(key,{}).get('label','Section')
def display(key):
    return CATALOG.get(key,{}).get('title')
