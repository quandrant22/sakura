"""plugins — Изолированные прикладные вертикали Сакуры (вынесены из sakura_core/).

Пакеты:
  • plugins.muiv   — оркестратор ЛК МУИВ/Moodle, решатель тестов, учебная аналитика;
  • plugins.gaming — VLM-компаньоны для игр (SnowRunner навигатор, авто-маппинг HUD).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class PluginDescriptor:
    id: str
    package: str
    description: str


REGISTERED_PLUGINS: tuple[PluginDescriptor, ...] = (
    PluginDescriptor("muiv", "plugins.muiv", "Автоматизация ЭИОС МУИВ / Moodle и решение тестов"),
    PluginDescriptor("gaming", "plugins.gaming", "Игровые VLM-компаньоны (SnowRunner, HUD Mapper)"),
)
