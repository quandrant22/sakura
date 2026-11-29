/**
 * popup.js — Управление состоянием всплывающего окна Sakura Extension (MV3).
 * В Manifest V3 инлайн-скрипты запрещены CSP, поэтому весь код вынесен в этот файл.
 */

document.addEventListener("DOMContentLoaded", () => {
  const dot = document.getElementById("status-dot");
  const statusTitle = document.getElementById("status-title");
  const statusSubtitle = document.getElementById("status-subtitle");
  const reconnectBtn = document.getElementById("reconnect-btn");
  const reconnectIcon = document.getElementById("reconnect-icon");
  const versionBadge = document.getElementById("version-badge");

  let isUpdating = false;

  function renderStatus(info) {
    if (!info) {
      dot.className = "dot error";
      statusTitle.textContent = "Ошибка расширения";
      statusSubtitle.textContent = "Service worker не ответил";
      return;
    }

    if (info.version && versionBadge) {
      versionBadge.textContent = "v" + info.version;
    }

    if (info.connected) {
      dot.className = "dot connected";
      statusTitle.textContent = "Подключено к агенту";
      statusSubtitle.textContent = info.port ? `Порт WS: ${info.port}` : "Связь с агентом активна";
    } else if (info.isConnecting) {
      dot.className = "dot connecting";
      statusTitle.textContent = "Поиск агента...";
      statusSubtitle.textContent = "Проверка портов 8766–8769";
    } else {
      dot.className = "dot disconnected";
      statusTitle.textContent = "Агент не найден";
      statusSubtitle.textContent = "Запустите Sakura Desktop";
    }
  }

  function fetchStatus() {
    try {
      chrome.runtime.sendMessage({ type: "get_status" }, (resp) => {
        if (chrome.runtime.lastError) {
          console.warn("[Sakura Popup]", chrome.runtime.lastError.message);
          renderStatus(null);
          return;
        }
        renderStatus(resp);
      });
    } catch (err) {
      console.error("[Sakura Popup] Ошибка запроса статуса:", err);
      renderStatus(null);
    }
  }

  // Первоначальный запрос статуса
  fetchStatus();

  // Периодический опрос каждые 1.5 сек пока открыт попап
  const pollTimer = setInterval(fetchStatus, 1500);
  window.addEventListener("unload", () => clearInterval(pollTimer));

  // Кнопка принудительного переподключения
  if (reconnectBtn) {
    reconnectBtn.addEventListener("click", () => {
      if (isUpdating) return;
      isUpdating = true;
      if (reconnectIcon) reconnectIcon.classList.add("spin");
      dot.className = "dot connecting";
      statusTitle.textContent = "Подключение...";
      statusSubtitle.textContent = "Опрос портов...";

      chrome.runtime.sendMessage({ type: "reconnect" }, () => {
        setTimeout(() => {
          fetchStatus();
          if (reconnectIcon) reconnectIcon.classList.remove("spin");
          isUpdating = false;
        }, 600);
      });
    });
  }
});
