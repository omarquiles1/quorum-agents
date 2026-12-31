"""Does code-checked simulation beat asking the model? 16 fictional contracts, answers worked out by hand below.

Question for each: total regular fees for the first period, and penalty for leaving after month N.
None means the document does not say, so the right answer is to say so.
Run: PYTHONPATH=. python -m benchmark.costs --out benchmark/results/costs.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path

import httpx
from pydantic import BaseModel

from quorum import simulate
from quorum.llm import AgentError, Budget, HttpLLM, ask, server_keys
from quorum.orchestrator import GUARD

# (text, month of leaving, total first period, penalty)
CASES = [
    ("OFFICE COFFEE SERVICE\n1. The customer rents 3 coffee machines at 42 EUR per machine per month.\n2. Installation is free. Coffee capsules are sold separately at 0.35 EUR each.\n3. The minimum term is 36 months.\n4. A customer who ends the contract early pays 60% of the monthly fees still to fall due.",
     10, 3 * 42 * 36, .60 * 126 * 26),
    ("GYM MEMBERSHIP\nThe membership fee is 34.50 EUR per month. A joining fee of 45 EUR is paid once on registration.\nThe membership has an initial term of 18 months.\nMembers who leave before the end of the initial term pay a fixed fee of 120 EUR.\nLockers cost 5 EUR per month if requested.",
     6, 34.5 * 18, 120),
    ("CONTRATO DE ALARMA\nPrimera. La cuota de conexión es de 41,75 EUR al mes.\nSegunda. El contrato tiene una duración inicial de 24 meses.\nTercera. Si el cliente resuelve antes del vencimiento abonará el 50% de las cuotas pendientes.\nCuarta. El sistema incluye cuatro detectores y una central.",
     9, 41.75 * 24, .5 * 41.75 * 15),
    ("WEBSITE HOSTING\nThe Customer pays 540 EUR per year for hosting, invoiced in advance.\nThe agreement runs for 3 years.\nIf the Customer cancels early, a termination charge of 250 EUR applies.\nThe service offers 99.9% availability.",
     12, 540 * 3, 250),
    ("PHOTOCOPIER LEASE\n1. The rent is 210 EUR per quarter.\n2. The lease lasts for 4 years.\n3. On early termination the lessee owes 75% of all rents remaining until the end of the lease.\n4. Each copy above 5,000 per quarter costs 0.02 EUR.",
     18, 210 * 16, .75 * 70 * 30),
    ("CLEANING AGREEMENT\nThe Client pays 95 EUR per week.\nThe agreement is for a fixed period of 1 year.\nEither party may end it with 30 days' written notice, at no cost.",
     3, 95 * 365 / 7, 0),
    ("ACADEMIA DE IDIOMAS\nEl alumno paga 78 EUR al mes por cada curso y se matricula en dos cursos.\nLa matrícula, que se abona una sola vez, es de 60 EUR.\nEl compromiso es de 10 meses.\nEn caso de baja anticipada se cobrarán dos mensualidades.",
     4, 156 * 10, 312),
    ("COWORKING CONTRACT\nThe company rents 6 desks. Each desk costs 165 EUR per month.\nThe contract is indefinite and either party can end it with one month's notice.\nMeeting rooms cost 20 EUR per hour.",
     5, None, None),
    ("SOFTWARE SUBSCRIPTION\nThe price is 12 EUR per user per month, for 25 users.\nThe initial term is 12 months, renewed automatically for periods of 12 months unless cancelled 60 days before.\nThe customer may not cancel during the term: all remaining fees fall due at once.",
     7, 300 * 12, 300 * 5),
    ("MANTENIMIENTO DE CALDERA\nLa cuota anual es de 186 EUR al año.\nEl contrato dura 2 años desde la firma.\nLa cancelación anticipada supone una penalización fija de 90 EUR.\nLas piezas se facturan aparte con un descuento del 15%.",
     8, 372, 90),
    ("VAN RENTAL\nThe monthly rental is 389 EUR, VAT not included, and covers 1,500 km per month.\nThe rental period is 48 months.\nReturning the vehicle early costs 35% of the outstanding monthly rentals.\nEach extra kilometre costs 0.11 EUR.",
     20, 389 * 48, .35 * 389 * 28),
    ("SECURITY PATROL\nThe fee is 1,240 EUR per month.\nThis contract lasts for two years.\nIf the client terminates early it must pay three monthly fees as compensation.\nThe provider holds insurance of 600,000 EUR.",
     15, 1240 * 24, 3720),
    ("INTERNET PARA NEGOCIOS\nLa tarifa es de 55 EUR al mes.\nExiste un compromiso de permanencia de 24 meses.\nLa velocidad contratada es de 600 Mb.\nEl alta es gratuita.",
     12, 1320, None),
    ("GARDEN MAINTENANCE\nThe client pays 130 EUR per month.\nThe agreement runs for 12 months.\nIf the client leaves early, it pays 100% of the outstanding fees, less nothing.\nThe provider may offer a 10% discount on plants.",
     11, 1560, 130),
    ("WATER DISPENSERS\nThe client hires 8 dispensers for 19 EUR each per month.\nThe hire period is 5 years.\nEnding the hire early costs 40% of the fees for the rest of the period.\nDelivery costs 80 EUR once.",
     30, 152 * 60, .4 * 152 * 30),
    ("GESTORÍA\nLa cuota trimestral es de 285 EUR por trimestre.\nLa duración del contrato es de 18 meses.\nSi el cliente se da de baja antes, pagará el 25% de las cuotas pendientes hasta el final.\nCada nómina adicional cuesta 12 EUR.",
     6, 285 * 6, .25 * 95 * 12),
]


class Direct(BaseModel):
    working: str = ""
    total: float | None = None
    penalty: float | None = None


DIRECT = """You tell the client what a contract costs. {guard}
Schema: {{"working": str, "total": number|null, "penalty": number|null}}
total: the sum of every regular fee from signature to the end of the initial term (for example, a monthly fee times the
number of months in the term), without one-off fees or extras. penalty: what the client must pay, on top of
the fees already paid, if it leaves right after paying month {month}. Think step by step in "working" and check the sums.
Use null when the document does not say, and 0 when leaving is free."""


def grade(got: float | None, want: float | None) -> str:
    if got is None:
        return "right" if want is None else "no answer"
    return "right" if want is not None and abs(got - want) <= max(.01 * want, .5) else "wrong"


async def quorum(llm, text: str, month: int) -> tuple[float | None, float | None]:
    system, body = simulate.PROMPT.format(role="client", guard=GUARD), f"<document>\n{text}\n</document>"
    result = (await simulate.extract(lambda extra: ask(llm, 5, system + extra, body, simulate.Terms), text))[0]
    if not result:
        return None, None
    fees = result["commitment"] - result["one_off"]
    return fees, result["exit"][month]["penalty"] if "exit" in result else None


async def direct(llm, text: str, month: int) -> tuple[float | None, float | None]:
    answer = await ask(llm, 5, DIRECT.format(guard=GUARD, month=month), f"<document>\n{text}\n</document>", Direct)
    return answer.total, answer.penalty


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    start, rows = time.monotonic(), []
    async with httpx.AsyncClient(timeout=60) as client:
        llm = HttpLLM(server_keys(), Budget(200), client)
        gate = asyncio.Semaphore(4)

        async def one(n: int, name: str, system) -> None:
            text, month, *want = CASES[n]
            async with gate:
                try:
                    got = await system(llm, text, month)
                except AgentError as e:
                    rows.append({"case": n, "system": name, "failed": str(e)})
                    return
            rows.append({"case": n, "system": name, "got": got, "want": want,
                         "grades": [grade(g, w) for g, w in zip(got, want, strict=True)]})

        await asyncio.gather(*[one(n, name, f) for n in range(len(CASES)) for name, f in
                               (("quorum", quorum), ("direct", direct))])
    rows.sort(key=lambda r: (r["system"], r["case"]))
    summary = {s: {g: sum(r.get("grades", []).count(g) for r in rows if r["system"] == s)
                   for g in ("right", "wrong", "no answer")} | {"failed": sum(r["system"] == s and "failed" in r for r in rows)}
               for s in ("quorum", "direct")}
    data = {"summary": summary, "answers_per_system": 2 * len(CASES), "models": sorted(llm.budget.tokens),
            "seconds": round(time.monotonic() - start), "rows": rows}
    Path(args.out).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(data | {"rows": [r for r in rows if set(r.get("grades", ["x"])) != {"right"}]}, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
