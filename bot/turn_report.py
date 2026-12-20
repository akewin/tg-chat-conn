"""Dados do pedido no Telegram, sem conteúdo do prompt nem identificadores de login."""
from dataclasses import dataclass, field
import time


CONTINUE = "Continue a tarefa interrompida de onde parou."


@dataclass(frozen=True)
class Delivery:
    origin: str
    started: float = field(default_factory=time.monotonic)
    confirmed: float | None = None
    view: object = field(default=None, repr=False, compare=False)

    def report(self, used):
        seconds = max(0, int(time.monotonic() - self.started))
        change = f"🔄 Troca automática · {self.origin} → {used}" if self.origin != used else ""
        return "\n".join(filter(None, (f"👤 Conta usada · {used}", change,
                          f"⏱ Espera total · {seconds//60}min {seconds%60:02}s · inclui confirmação")))


def token_rows(meter):
    _, inputs, cache, output, reasoning = meter.total
    def number(value):
        return f"{value:,}".replace(",", ".")

    ratio = f" ({100 * cache / inputs:.2f}%)".replace(".", ",") if inputs else ""
    rows = [f"Entrada · {number(inputs)}", f"↳ Em cache · {number(cache)}{ratio}",
            f"↳ Sem cache · {number(max(0, inputs-cache))}", "",
            f"Saída · {number(output)}", f"↳ Raciocínio · {number(reasoning)}"]
    if meter.finished:
        rows.extend(["", *meter.efficiency()])
    if meter.window is not None:
        filled = min(10, max(0, round(meter.window / 10)))
        rows.extend(["", f"Contexto da última chamada · ≈{meter.window}%",
                     "▰" * filled + "▱" * (10 - filled)])
    if meter.delta is not None:
        delta = "sem variação detectável" if meter.delta == 0 else f"≈{meter.delta:g} pp".replace(".", ",")
        rows.append("Cota semanal · " + delta)
    return rows
