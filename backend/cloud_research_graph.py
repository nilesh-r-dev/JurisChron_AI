"""Small evidence graph from explicitly supplied, approved public passages.

Edges mean "explicitly mentions", NOT applies, repeals, or determines a case.
No inference from bare section numbers; no private material is accepted.
"""
import re
from backend import cloud_shared as shared, cloud_catalog as catalog

def public_graph(rows):
    nodes={};edges=[]
    for row in rows[:500]:
        if row.get('source_kind') not in ('public_law','public_judgment') or not shared.official(row.get('source_url')):
            continue
        source_id=row.get('source_id');chunk=row.get('chunk_no')
        if source_id is None or chunk is None:continue
        sid=f"source:{source_id}:{chunk}"
        source={'id':sid,'kind':'source','title':row.get('filename',''),'locator':row.get('source_reference',''),'url':row['source_url']}
        nodes[sid]=source
        # Resolve only explicit, unambiguous named law references in sentences.
        for statement in shared.sentences(str(row.get('content',''))[:5500]):
            if not shared.act_names(statement) or not re.search(r'\b(?:section|article|rule|regulation)s?\s*\d',statement,re.I):continue
            ref=shared.exact_ref(statement)
            if not isinstance(ref,tuple):continue
            act,num=ref;rid=f"provision:{act}:{num}"
            nodes[rid]={'id':rid,'kind':'provision','act':catalog.display(act) or act,'reference':catalog.label(act)+' '+num}
            edge={'source':sid,'target':rid,'relation':'explicit_mention','evidence':statement[:550]}
            if edge not in edges:edges.append(edge)
    return {'nodes':list(nodes.values()),'edges':edges}
