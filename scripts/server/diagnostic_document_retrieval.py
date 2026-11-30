"""Bounded local lexical retrieval of operator-authorized technical text.

BM25 over exact ASCII tokens and CJK unigrams/bigrams. Return verbatim
paragraph windows and document/span digests, never an executable relation.
No storage, network, embedding model, model calls or implicit prompt input.
"""
from collections import Counter
import hashlib
import math
import re

SCHEMA="AAS-LOCAL-DOCUMENT-RETRIEVAL/1"
MAX_DOCUMENT_CHARS=40000
MAX_QUERY_CHARS=1200
MAX_PARAGRAPHS=256
MAX_RESULTS=4
MAX_WINDOW_CHARS=2400
K1=1.2
B=0.75

def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def _tokens(text):
    out=[]
    for s in re.findall(r"[a-zA-Z0-9_]+|[\u3400-\u9fff]+",text.casefold()):
        if re.fullmatch(r"[\u3400-\u9fff]+",s):
            out.extend(s)
            out.extend(s[i:i+2] for i in range(len(s)-1))
        else:
            out.append(s)
    return out

def _paragraphs(text):
    # Offsets refer to unchanged Unicode text, including CRLF if supplied.
    spans=[]
    for m in re.finditer(r"\S[\s\S]*?(?=\r?\n[ \t]*\r?\n|\Z)",text):
        start,end=m.span()
        if end>start:spans.append((start,end))
    return spans

def retrieve(payload):
    if not isinstance(payload,dict) or set(payload)!={"document","query","authorized"} or payload["authorized"] is not True:
        raise ValueError("请确认有权在本机处理资料，并提供原文及检索目标")
    text,query=payload["document"],payload["query"]
    if not isinstance(text,str) or not isinstance(query,str) or not text.strip() or not query.strip():
        raise ValueError("请输入非空技术资料与检索目标")
    if len(text)>MAX_DOCUMENT_CHARS or len(query)>MAX_QUERY_CHARS or "\x00" in text or "\x00" in query:
        raise ValueError("资料或目标超出限制；不截断原文，请按章节提交")
    paragraphs=_paragraphs(text)
    if not paragraphs or len(paragraphs)>MAX_PARAGRAPHS:
        raise ValueError("段落数量超出限制，请按章节提交")
    tokens=[Counter(_tokens(text[a:b])) for a,b in paragraphs]
    q=set(_tokens(query))
    df=Counter(t for c in tokens for t in c if t in q)
    n=len(tokens)
    lengths=[sum(c.values()) for c in tokens]
    avg=max(sum(lengths)/n,1.0)
    ranked=[]
    for i,c in enumerate(tokens):
        norm=K1*(1-B+B*lengths[i]/avg)
        score=sum(math.log1p((n-df[t]+0.5)/(df[t]+0.5))*c[t]*(K1+1)/(c[t]+norm)
                  for t in sorted(q.intersection(c)))
        if score>0:ranked.append((-score,i))
    ranked.sort()
    results=[]
    omitted=0
    covered=set()
    for neg,i in ranked:
        if i in covered:continue
        # Return full adjacent paragraphs, not generated summaries or silently
        # clipped evidence. Oversize windows require manual section review.
        lo,hi=max(0,i-1),min(n-1,i+1)
        a,b=paragraphs[lo][0],paragraphs[hi][1]
        if b-a>MAX_WINDOW_CHARS:
            omitted+=1
            continue
        if len(results)>=MAX_RESULTS:break
        window=text[a:b]
        results.append({"paragraph":i+1,"context_paragraphs":[lo+1,hi+1],
                        "start":a,"end":b,"text":window,"sha256":_sha(window),
                        "score":round(-neg,6)})
        covered.update(range(lo,hi+1))
    return {"schema":SCHEMA,"document_sha256":_sha(text),"document_chars":len(text),
            "paragraph_count":n,"matched_paragraphs":len(ranked),
            "results":results,"oversize_windows_skipped":omitted,
            "returned_chars":sum(len(x["text"]) for x in results),
            "generation_calls":0,"input_tokens":0,"output_tokens":0,
            "complete_scope_verified":False,"execution_authorized":False}
