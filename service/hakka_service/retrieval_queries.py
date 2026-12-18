"""Bounded meaning-to-headword query expansion, never an answer source.

The known correspondence is user supplied and synced to shared Hakka rules.
It only expands retrieval; no matching chunk means no dictionary citation.
"""
import re

MEANING_ALIASES = ("火上加油", "火上澆油", "火上添油", "火缽添油")


def literal_translation_request(question: str) -> bool:
    """How-to-say questions ask for corresponding expressions, not literal prose translation."""
    if re.search(r'(?:不要|不是|而非|不必|別)(?:直接)?翻譯', question):
        return False
    return bool(re.search(r'翻成|翻譯|華語轉客語', question))


def meaning_target(question: str) -> str:
    query = question.strip()
    # The scenario desk puts the user's actual material after this label.
    material = re.search(r'(?:^|\n)我的內容[：:]\s*(.+)$', query, re.S)
    if material:
        query = material.group(1).strip()
    quoted = re.search(r'[「『\"“](.+?)[」』\"”]', query, re.S)
    if quoted:
        return quoted.group(1).strip()
    query = re.sub(r'^(?:請問|我想問|請教|請)(?:一下)?\s*', '', query)
    framed = re.search(r"(?:中|裡|裏)?形容(?!詞)(.+?)(?:的客語|的客家話|的熟語|的說法|有哪些|有哪幾)", query)
    if framed:
        return framed.group(1).strip(' 「」『』？?，,')
    language = r'(?:客家話|客家語|客語|客話)'
    describing = r'(?:形容(?!詞)|描述|表達)'
    description = re.match(
        rf'^(?:(?:(?:如何|怎麼|怎樣)\s*(?:用|以)\s*{language}|(?:用|以)?\s*{language}\s*(?:要|可以)?\s*(?:如何|怎麼|怎樣)?)\s*(?:來)?\s*)?{describing}\s*[:：]?\s*(.+)$', query)
    if description:
        query = description.group(1)
        query = re.sub(r'(?:的)?(?:詞彙|詞語|熟語|說法)[？?。]*$', '', query)
    saying = r'(?:怎麼說|怎麼講|如何說|如何講|如何表達|怎麼表達)'
    prefix = re.match(rf'^(?:請問|請|用|以)?\s*{language}\s*(?:可以)?{saying}\s*[:：]?\s*(.+)$', query)
    if prefix:
        query = prefix.group(1)
    else:
        query = re.sub(rf'[，,\s]*(?:的|用|以)?{language}(?:可以|可|能|要|中|裡|的|\s)*{saying}.*$', '', query)
        query = re.sub(rf'[，,\s]*(?:有哪(?:些|幾種)|有什麼|有甚麼){language}(?:的)?(?:說法|講法|表達).*$', '', query)
        query = re.sub(r'(?:是甚麼|是什麼|什麼意思|甚麼意思|的意思|怎麼說|怎麼講).*$', '', query)
    query = re.sub(r'^(?:請問|我想問|請教)(?:一下)?\s*', '', query)
    return query.strip(' 「」『』\"“”？?，,。') or question.strip()


def retrieval_queries(question: str) -> list[str]:
    query = meaning_target(question)
    queries = [query]
    # Include both meaning variants and the approved headword, in both directions.
    # These are alternative searches, not a fabricated retrieval result.
    if any(alias in query for alias in MEANING_ALIASES):
        queries.extend(["火上加油 火上澆油 火上添油", "火缽添油"])
        if query == "火缽添油":
            queries.append("火上加油")
    return list(dict.fromkeys(queries))[:3]
