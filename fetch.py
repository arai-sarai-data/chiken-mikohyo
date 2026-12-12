"""臨床試験、結果は公表されたか：ClinicalTrials.gov（API v2）の完了・中止した第2〜4相の介入試験について、
結果が登録簿に掲載されたか、結果論文が登録簿にリンクされているかを調べ、主導者（スポンサー）ごとに未公表率を出す。"""
import datetime as dt
from collections import defaultdict

from lib import oc

API = "https://clinicaltrials.gov/api/v2/studies"
FIELDS = "NCTId,BriefTitle,LeadSponsorName,LeadSponsorClass,PrimaryCompletionDate,Phase,OverallStatus,HasResults,ReferenceType,LocationCountry"
GRACE_YEARS = 2


def fetch_all():
    lim = dt.date.today().replace(year=dt.date.today().year - GRACE_YEARS).isoformat()
    adv = ("AREA[StudyType]INTERVENTIONAL AND AREA[Phase](PHASE2 OR PHASE3 OR PHASE4) "
           "AND AREA[PrimaryCompletionDate]RANGE[2010-01-01,%s]" % lim)
    out, token, page = [], None, 0
    while True:
        p = {"filter.overallStatus": "COMPLETED|TERMINATED", "filter.advanced": adv, "fields": FIELDS,
             "pageSize": 1000, "format": "json", "countTotal": "true"}
        if token:
            p["pageToken"] = token
        j = oc.get(API, params=p, as_json=True, cache="ctg_%s_%d.json" % (lim[:7], page))
        if page == 0:
            oc.log("total", j.get("totalCount"))
        out += j.get("studies", [])
        token = j.get("nextPageToken")
        page += 1
        if not token:
            break
    oc.check(len(out) > 20000, "試験の件数が少なすぎます(%d)" % len(out))
    return out


def run():
    studies = fetch_all()
    trials = []
    for s in studies:
        ps = s.get("protocolSection", {})
        idm = ps.get("identificationModule", {})
        sp = ps.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {})
        st = ps.get("statusModule", {})
        refs = ps.get("referencesModule", {}).get("references", []) or []
        locs = ps.get("contactsLocationsModule", {}).get("locations", []) or []
        countries = {l.get("country") for l in locs if l.get("country")}
        pub = any(r.get("type") in ("RESULT", "DERIVED") for r in refs)
        trials.append({"id": idm.get("nctId"), "title": idm.get("briefTitle", ""), "sponsor": sp.get("name", "").strip(),
                       "cls": sp.get("class", ""), "date": (st.get("primaryCompletionDateStruct") or {}).get("date", ""),
                       "results": bool(s.get("hasResults")), "pub": pub, "jp": "Japan" in countries,
                       "phase": "/".join(ps.get("designModule", {}).get("phases", []) or [])})
    oc.check(sum(1 for t in trials if t["id"]) == len(trials), "試験番号のない記録があります（形式の変化？）")
    oc.check(0.2 < sum(t["results"] for t in trials) / len(trials) < 0.9, "結果掲載の割合が想定外です")
    for t in trials:
        t["unrep"] = not (t["results"] or t["pub"])

    def by_sponsor(rows, minn):
        g = defaultdict(list)
        for t in rows:
            g[t["sponsor"]].append(t)
        out = []
        for k, v in g.items():
            if len(v) < minn:
                continue
            u = sum(t["unrep"] for t in v)
            out.append({"sponsor": k, "cls": {"INDUSTRY": "企業", "OTHER": "大学・病院など", "NIH": "米国立衛生研究所", "OTHER_GOV": "政府機関",
                                               "NETWORK": "研究ネットワーク", "FED": "米連邦機関"}.get(v[0]["cls"], v[0]["cls"]),
                        "rate": u / len(v), "unrep": u, "n": len(v), "res": sum(t["results"] for t in v) / len(v)})
        return out

    jp = [t for t in trials if t["jp"]]
    oc.check(len(jp) > 1500, "日本で行われた試験が少なすぎます(%d)" % len(jp))
    jp_s = by_sponsor(jp, 10)
    gl_s = by_sponsor(trials, 40)
    cols = [{"key": "sponsor", "label": "主導者（スポンサー）", "label_en": "Sponsor"}, {"key": "cls", "label": "種類", "label_en": "Type"},
            {"key": "rate", "label": "未公表率", "label_en": "Unreported", "type": "num", "fmt": "pct", "bar": True},
            {"key": "unrep", "label": "未公表の試験", "label_en": "Unreported trials", "type": "num"}, {"key": "n", "label": "対象の試験", "label_en": "Trials", "type": "num"},
            {"key": "res", "label": "登録簿への結果掲載率", "label_en": "Results posted", "type": "num", "fmt": "pct"}]
    meth = ("ClinicalTrials.gov に登録された介入試験のうち、第2〜4相で、状態が完了または中止、主要な完了日が2010年1月以降かつ%d年以上前のものを対象にしました。"
            "『未公表』は、結果が登録簿に掲載されておらず、結果論文（登録者が結果として登録した論文、またはPubMedから自動でリンクされた論文）もないものです。"
            "日本の試験は、実施施設に日本が含まれるものです。" % GRACE_YEARS)
    meth_en = ("Interventional phase 2-4 trials on ClinicalTrials.gov, completed or terminated, primary completion 2010 to %d+ years ago. "
               "'Unreported' = no results posted and no linked result/derived publication." % GRACE_YEARS)
    R = []
    for cls, lab, lab_en in (("企業", "企業", "Companies"), ("大学・病院など", "大学・病院", "Academia")):
        rows = sorted([s for s in jp_s if s["cls"] == cls], key=lambda x: (-x["rate"], -x["n"]))
        if rows:
            R.append({"id": "jp-" + ("ind" if cls == "企業" else "aca"), "tab": "日本・" + lab, "tab_en": "Japan: " + lab_en,
                      "title": "日本で行われた試験の未公表率（%s）" % lab, "title_en": "Unreported rate, trials in Japan (%s)" % lab_en,
                      "desc": "対象の試験が10件以上の主導者。未公表率が高い順。", "rows": rows, "columns": cols, "method": meth, "method_en": meth_en,
                      "share_label": "sponsor", "share_value": "rate"})
    for cls, lab, lab_en in (("企業", "企業", "Companies"), ("大学・病院など", "大学・病院", "Academia")):
        rows = sorted([s for s in gl_s if s["cls"] == cls], key=lambda x: (-x["rate"], -x["n"]))
        R.append({"id": "gl-" + ("ind" if cls == "企業" else "aca"), "tab": "世界・" + lab, "tab_en": "World: " + lab_en,
                  "title": "世界の試験の未公表率（%s）" % lab, "title_en": "Unreported rate worldwide (%s)" % lab_en,
                  "desc": "対象の試験が40件以上の主導者。", "rows": rows, "columns": cols, "method": meth, "method_en": meth_en,
                  "share_label": "sponsor", "share_value": "rate"})
    yr = defaultdict(lambda: [0, 0, 0, 0])
    for t in trials:
        y = t["date"][:4]
        if y.isdigit():
            a = yr[y]; a[0] += 1; a[1] += t["unrep"]
            if t["jp"]:
                a[2] += 1; a[3] += t["unrep"]
    years = [{"year": y + "年", "all": v[1] / v[0], "jp": (v[3] / v[2]) if v[2] else None, "n": v[0]} for y, v in sorted(yr.items())]
    R.append({"id": "year", "tab": "年ごと", "tab_en": "By year", "title": "完了した年ごとの未公表率", "title_en": "Unreported rate by completion year",
              "rows": years, "method": meth, "method_en": meth_en, "share_label": "year", "share_value": "all",
              "columns": [{"key": "year", "label": "主要な完了年", "label_en": "Year"}, {"key": "all", "label": "世界", "label_en": "World", "type": "num", "fmt": "pct", "bar": True},
                          {"key": "jp", "label": "日本の試験", "label_en": "Japan", "type": "num", "fmt": "pct"}, {"key": "n", "label": "試験数", "label_en": "Trials", "type": "num"}]})
    ujp = sum(t["unrep"] for t in jp)
    meta = {"data_period": "主要な完了日 2010年〜%d年" % (dt.date.today().year - GRACE_YEARS),
            "headline": "日本で行われ、終わってから%d年以上たった臨床試験の%.0f%%（%d件）は、結果が登録簿にも登録簿にリンクされた論文にも出ていません。" % (GRACE_YEARS, ujp / len(jp) * 100, ujp),
            "headline_en": "%.0f%% of completed trials run in Japan (%d) have no results posted or linked publications." % (ujp / len(jp) * 100, ujp),
            "stats": [{"label": "日本で行われた試験の未公表率", "label_en": "Unreported (Japan)", "value": ujp / len(jp), "fmt": "pct"},
                      {"label": "未公表の試験（日本）", "label_en": "Unreported trials (Japan)", "value": ujp, "unit": "件"},
                      {"label": "調べた試験（世界）", "label_en": "Trials checked", "value": len(trials), "unit": "件"}],
            "sources": [{"name": "ClinicalTrials.gov", "org": "U.S. National Library of Medicine", "url": "https://clinicaltrials.gov/", "license": "パブリックドメイン（米国政府の著作物）"}]}
    search = [{"n": s["sponsor"], "s": s["cls"], "k": [["未公表率", "%.0f%%" % (s["rate"] * 100)], ["対象", "%d件" % s["n"]]]} for s in gl_s + [x for x in jp_s if x["n"] < 40]]
    oc.write(meta, R, search=search)


if __name__ == "__main__":
    oc.main(run)
