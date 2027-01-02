"""Build a local graph from an explicitly exported APPROVED PUBLIC source JSON array."""
import argparse,json
from pathlib import Path
from backend.cloud_research_graph import public_graph
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('public_sources',type=Path);p.add_argument('output',type=Path)
    args=p.parse_args()
    if args.public_sources.resolve()==args.output.resolve():p.error('Choose a distinct output path')
    if args.public_sources.stat().st_size>8*1024*1024:p.error('Input exceeds 8 MiB')
    data=json.loads(args.public_sources.read_text(encoding='utf-8'))
    if not isinstance(data,list) or len(data)>500 or any(not isinstance(row,dict) for row in data):p.error('Use up to 500 source dictionaries')
    graph=public_graph(data)
    with args.output.open('x',encoding='utf-8') as f:json.dump(graph,f,ensure_ascii=False,indent=2)
    print(f"{len(graph['nodes'])} nodes, {len(graph['edges'])} explicit-mention relationships")
if __name__=='__main__':main()
