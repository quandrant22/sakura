"""Тесты универсального детектора игр (Этап 5)."""
from desktop.core.game_catalog import CatalogEntry, GameCatalog, best_pe_title
from desktop.core.game_detect import classify


def test_classify_standalone_with_3d_api_and_pe_title():
    # Standalone / пиратская сборка вне папок лаунчеров, но fullscreen + DirectX/Vulkan + PE-название
    info = classify(
        "MyIndie-Win64-Shipping.exe",
        r"D:\Downloads\Repack\Binaries\Win64\MyIndie-Win64-Shipping.exe",
        "",
        fullscreen=True,
        has_3d_api=True,
        pe_title="Hollow Odyssey",
    )
    assert info is not None
    assert info.name == "Hollow Odyssey"
    assert "3D" in info.reason


def test_classify_engine_runtime_windowed():
    # Оконный режим с UnityPlayer.dll / Vulkan — определяется без fullscreen
    info = classify(
        "game_client.exe",
        r"E:\CustomFolder\game_client.exe",
        "Starlight Chronicles",
        fullscreen=False,
        has_game_engine=True,
    )
    assert info is not None
    assert info.name == "Starlight Chronicles"


def test_classify_catalog_entry_priority():
    entry = CatalogEntry(title="Cyberpunk 2077", launcher="GOG", install_dir="d:\\my_gog\\cp2077\\")
    info = classify(
        "bin_x64.exe",
        r"D:\my_gog\cp2077\bin\x64\bin_x64.exe",
        "",
        catalog_entry=entry,
    )
    assert info is not None
    assert info.name == "Cyberpunk 2077"
    assert "GOG" in info.reason


def test_blacklist_blocks_browsers_and_ides_even_with_3d_api():
    for exe in ("chrome.exe", "code.exe", "pycharm64.exe", "obs64.exe", "hoyoplay.exe", "discord.exe"):
        assert classify(exe, f"C:\\Apps\\{exe}", fullscreen=True, has_3d_api=True, has_game_engine=True) is None


def test_pe_title_filters_generic_names():
    assert best_pe_title({"ProductName": "Bootstrap Packaged Game", "FileDescription": "Elden Ring"}) == "Elden Ring"
    assert best_pe_title({"ProductName": "Unreal Engine", "FileDescription": "game.exe"}) == ""


def test_game_catalog_match_path():
    cat = GameCatalog()
    cat._entries = [
        CatalogEntry("Genshin Impact", "HoYoPlay", "d:\\hoyoplay\\games\\genshin impact game\\"),
        CatalogEntry("Atomic Heart", "VK Play", "e:\\vk play\\atomic heart\\"),
    ]
    m1 = cat.match_path(r"D:\HoYoPlay\games\Genshin Impact game\GenshinImpact.exe")
    assert m1 is not None and m1.title == "Genshin Impact" and m1.launcher == "HoYoPlay"
    m2 = cat.match_path(r"E:\VK Play\Atomic Heart\AtomicHeart.exe")
    assert m2 is not None and m2.title == "Atomic Heart" and m2.launcher == "VK Play"
