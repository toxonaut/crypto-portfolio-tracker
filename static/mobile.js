// Resume live values without reloading charts or discarding form input.
let hiddenAt;
document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
        hiddenAt = Date.now();
        return;
    }
    if (!hiddenAt || Date.now() - hiddenAt < 30000) return;
    hiddenAt = null;
    if (document.getElementById('newPortfolioOverview')) refreshNewPortfolio();
    else if (document.getElementById('krakenRows')) {
        if (!document.querySelector('#krakenRows input:focus')) loadKrakenPortfolio();
    } else if (location.pathname === '/statistics') updateNewStatistics();
});
window.addEventListener('pageshow', event => {
    if (event.persisted) location.reload();
});
