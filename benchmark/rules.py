"""How often are the legal checks right? Three fictional documents written, with their answers, before the only run.

d = differs, s = silent, m = meets. Run: PYTHONPATH=. python -m benchmark.rules --out benchmark/results/rules.json
"""
import argparse
import asyncio
import collections
import json
import time
from pathlib import Path

import httpx

from quorum.llm import Budget, HttpLLM, server_keys
from quorum.memory import Memory
from quorum.orchestrator import review

DOCS = [
    (["inclusion", "tender"], """PLIEGO PARA EL SERVICIO DE COMEDOR DE UN CENTRO DE DÍA (ficticio)
1. El contrato comprende la elaboración y el servicio de 80 comidas diarias en el centro de día municipal.
2. El contrato se divide en dos lotes: cocina y servicio de sala.
3. El adjudicatario depositará una garantía definitiva del 5% del precio final ofertado, sin IVA.
4. La Administración pagará en los 45 días siguientes a la conformidad de cada factura.
5. Se considerará anormalmente baja la oferta que rebaje en más de un 20% la media de las presentadas.
6. Por cada día de demora se impondrá una penalidad de 0,60 euros por cada 1.000 euros del precio.
7. Como condición especial de ejecución, el 10% de los productos será de agricultura ecológica.
8. El presupuesto incluye 96.000 EUR de costes salariales, sin más desglose.
9. El comedor dispone de entrada sin escalones, aseo adaptado y mesas accesibles para sillas de ruedas.
10. No se admitirá personal de nacionalidad extranjera.""",
     {"tender-lots": "m", "tender-guarantee": "m", "tender-payment": "d", "tender-low-bids": "m", "tender-delay": "m",
      "tender-social-condition": "m", "tender-wages": "d", "access": "m", "no-discrimination": "d"}),
    (["heating"], """CONTRATO DE MANTENIMIENTO DE LA SALA DE CALDERAS DE UN HOTEL (ficticio)
1. La sala de calderas tiene una potencia térmica nominal de 240 kW.
2. La empresa mantenedora habilitada realizará el mantenimiento durante la vigencia de este contrato.
3. Los registros de las operaciones se guardarán durante seis años.
4. La inspección de eficiencia energética se hará cada 5 años.
5. Las zonas comunes se calentarán a 20 grados en invierno y se enfriarán a 23 grados en verano.
6. El consumo de cada planta no se mide por separado y se reparte a partes iguales entre los arrendatarios.""",
     {"rite-contract": "m", "rite-records": "m", "rite-inspection": "d", "rite-heating": "m", "rite-cooling": "d",
      "rite-metering": "d", "rite-certificate": "s"}),
    (["contract", "inclusion"], """CONDICIONES DEL SERVICIO DE TELEASISTENCIA PARA PARTICULARES (ficticio)
1. El usuario, consumidor particular, pagará 29 EUR al mes con una permanencia de 12 meses.
2. Si se da de baja antes, pagará la totalidad de las cuotas de los 12 meses, sin importar el tiempo transcurrido.
3. La empresa podrá resolver el contrato en cualquier momento; el usuario no podrá hacerlo durante la permanencia.
4. Estas condiciones se entregan también en lectura fácil, en letra ampliada y en audio.
5. No se prestará el servicio a personas con enfermedades mentales.
6. La oficina de atención está a pie de calle y tiene bucle magnético y rampa.""",
     {"exit-proportional": "d", "exit-both-sides": "d", "clear-information": "m", "no-discrimination": "d", "access": "m"}),
]


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    out, start, rows = parser.parse_args().out, time.monotonic(), []
    async with httpx.AsyncClient(timeout=60) as client:
        async def one(n: int) -> None:
            packs, text, want = DOCS[n]
            got = {}
            async for e in review(text, HttpLLM(server_keys(), Budget(45), client), Memory(":memory:"), "b", packs):
                if e["type"] == "rules":
                    got = {r["rule"]: r["status"] for r in e["rows"]}
            names = {"d": "differs", "s": "silent", "m": "meets"}
            rows.extend({"doc": n, "rule": r, "want": names[w], "got": got.get(r, "no answer")} for r, w in want.items())
        await asyncio.gather(*[one(n) for n in range(len(DOCS))])
    rows.sort(key=lambda r: r["doc"])
    pairs = collections.Counter(f"{r['want']} -> {r['got']}" for r in rows)
    data = {"right": sum(r["want"] == r["got"] for r in rows), "labels": len(rows), "pairs": pairs,
            "false_meets": sum(r["got"] == "meets" != r["want"] for r in rows), "seconds": round(time.monotonic() - start),
            "rows": rows}
    Path(out).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(data | {"rows": [r for r in rows if r["want"] != r["got"]]}, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
