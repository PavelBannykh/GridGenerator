"""Генератор случайных электрических сетей.

Пакет предоставляет функции для генерации случайных моделей
электрических сетей, пригодных для расчёта установившегося режима.

Быстрый старт::

    from GridGenerator import generate_grid, get_profile

    # Получить предустановленный профиль
    profile = get_profile("simple_110")

    # Сгенерировать сеть с 10 узлами
    grid = generate_grid(bus_count=10, profile=profile, seed=42)

    print(f"Узлов: {len(grid.bus_list)}")
    print(f"Линий: {len(grid.line_list)}")

Доступные профили:
    - ``"M1"`` — городское кольцо 110 кВ (подпитка 220 кВ)
    - ``"M2"`` — региональная сеть 220/110 кВ
    - ``"M3"`` — магистраль 500/220 кВ
    - ``"M4"`` — сверхвысокое напряжение 750/500/330 кВ
    - ``"M5"`` — длинный радиал 220/110 кВ
    - ``"A"`` — городская кабельная 10/0.4 кВ
    - ``"B"`` — сельская ВЛ 10/0.4 кВ
    - ``"C"`` — смешанная 10/0.4 кВ
    - ``"simple_110"`` — одноуровневая 110 кВ (учебная)
"""

from GridGenerator.grid_generator import generate_grid
from GridGenerator.grid_profile import (
    GridArchitecture,
    GridProfile,
    Topology,
    TransformerConfig,
    VoltageLevelConfig,
)
from GridGenerator.model import (
    BranchKind,
    LinePassport,
    Route,
    RouteRole,
    Site,
    SiteRole,
    ThreeWindingTransformer,
    create_three_winding_transformer,
)
from GridGenerator.operating_scenarios import GeneratorCapability, OperatingScenario, ScenarioConfig
from GridGenerator.optional_dependencies import MissingDependencyError
from GridGenerator.transformer_catalog import (
    ShortCircuitTest,
    TransformerPassport,
    transformer_passport_for,
)
from GridGenerator.profiles import (
    PROFILE_CATALOG,
    get_profile,
    profile_a_urban_10kv,
    profile_b_rural_10kv,
    profile_c_mixed_10kv,
    profile_m1_110kv_urban_ring,
    profile_m2_220_110_regional,
    profile_m3_500_220_backbone,
    profile_m4_750_intersystem,
    profile_m5_220_long_radial,
    profile_simple_110kv,
)

__all__ = [
    # Главная функция
    "generate_grid",
    # Конфигурация
    "GridArchitecture",
    "GridProfile",
    "Topology",
    "VoltageLevelConfig",
    "TransformerConfig",
    "GeneratorCapability",
    "OperatingScenario",
    "ScenarioConfig",
    "MissingDependencyError",
    "BranchKind",
    "LinePassport",
    "ShortCircuitTest",
    "TransformerPassport",
    "ThreeWindingTransformer",
    "create_three_winding_transformer",
    "transformer_passport_for",
    "Route",
    "RouteRole",
    "Site",
    "SiteRole",
    # Каталог профилей
    "get_profile",
    "PROFILE_CATALOG",
    # Фабрики профилей
    "profile_m1_110kv_urban_ring",
    "profile_m2_220_110_regional",
    "profile_m3_500_220_backbone",
    "profile_m4_750_intersystem",
    "profile_m5_220_long_radial",
    "profile_a_urban_10kv",
    "profile_b_rural_10kv",
    "profile_c_mixed_10kv",
    "profile_simple_110kv",
]
