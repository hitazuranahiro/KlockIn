(() => {
    const message = document.currentScript.dataset.unavailableMessage;

    window.klockinCanRenderChart = function (container) {
        if (typeof window.ApexCharts === "function") return true;

        const status = document.createElement("p");
        status.setAttribute("role", "status");
        status.className = "p-4 text-sm";
        status.textContent = message;
        container.replaceChildren(status);
        return false;
    };
})();
