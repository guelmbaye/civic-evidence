import json,sys
from extended_evidence import select
if __name__=='__main__':
    x=json.load(sys.stdin);print(json.dumps(select(x['question'],x['candidates'],timeout=65),ensure_ascii=True))
