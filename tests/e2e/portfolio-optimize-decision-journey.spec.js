const { test, expect } = require('@playwright/test');

test.use({ serviceWorkers: 'block' });

test('iPhone/WebKit: Portfolio Optimize follows one canonical decision journey', async ({ page }) => {
  const pageErrors = [];
  page.on('pageerror', error => pageErrors.push(error.message));

  await page.goto('/index.html');
  await page.waitForFunction(() => typeof window.setView === 'function');
  await page.evaluate(() => window.setView('market'));
  await page.waitForFunction(() => !!window.VestraMarket?.ensureLoaded);
  await page.evaluate(() => window.VestraMarket.ensureLoaded());

  await page.locator('[data-market-tool="portfolio"]').first().click();
  const sheet = page.locator('#marketSheet');
  await expect(sheet).toBeVisible({ timeout: 15_000 });
  await expect(sheet).toHaveAttribute('data-tool', 'portfolio');
  await page.waitForFunction(() =>
    !!window.VestraPortfolioHierarchy &&
    !!window.VestraPortfolioUI &&
    !!window.VestraPortfolioCollapsibles
  );

  // Replace portfolio body with a deterministic fixture in deliberately wrong
  // order. The canonical hierarchy must repair it before Portfolio UI presents it.
  await page.evaluate(() => {
    const content = document.getElementById('marketSheetContent');
    const cards = [
      ['plan', 'Plano de rebalanceamento'],
      ['map', 'Mapa da carteira'],
      ['overlap', 'Concentração e overlap'],
      ['rebalance', 'Onde melhora mais este capital?'],
      ['scenario', 'Se substituíres pelo mesmo valor'],
      ['swap', 'Alternativas no mesmo setor'],
    ];
    content.innerHTML = '<div class="market-decision-center" data-vpu-conviction="72" data-vpu-risk="90" data-vpu-review="0" data-vpu-state="Estável"><small>PORTFOLIO DECISION CENTER</small><h4>O que merece atenção agora</h4><span>Estável</span></div>' +
      cards.map(([kind, title]) =>
        `<div class="market-detail-card" data-ux-kind="${kind}"><h4>${title}</h4><p>Fixture ${kind}</p></div>`
      ).join('') +
      '<section class="market-portfolio-section" id="e2eBaseHoldings"><h3>Ações, ETFs e fundos</h3></section>';
    window.VestraPortfolioHierarchy.refresh();
  });

  const overview = sheet.locator('.vpu-overview');
  await expect(overview).toBeVisible();
  await expect(overview).toContainText('Risk Fit');
  await expect(overview).toContainText('Risk Fit sólido');
  await expect(overview).toContainText('maior é melhor');
  await expect(overview).not.toContainText('risco elevado');

  const explore = sheet.locator('[data-vpu-open-analysis]');
  await expect(explore).toBeVisible();
  await explore.click();
  await sheet.locator('[data-vpu-tab="optimize"]').click();

  const visibleCards = sheet.locator('.vpu-section-card:not(.vpu-hidden)');
  await expect(visibleCards).toHaveCount(3);
  await expect(sheet.locator('[data-vpu-tab="optimize"] .vpu-tab-count')).toHaveCount(0);
  await sheet.locator('[data-vpu-support]').click();
  await expect(visibleCards).toHaveCount(5);
  expect(await visibleCards.evaluateAll(nodes => nodes.map(n => n.dataset.uxKind))).toEqual([
    'swap', 'scenario', 'rebalance', 'map', 'plan'
  ]);

  const guide = sheet.locator('.vpu-optimize-guide');
  await expect(guide).toBeVisible();
  await expect(guide).toContainText('Encontrar alternativa');
  await expect(guide).toContainText('Simular impacto');
  await expect(guide).toContainText('Redistribuir capital');

  for (const kind of ['swap', 'scenario', 'rebalance', 'overlap', 'map', 'plan']) {
    await expect(sheet.locator(`[data-ux-kind="${kind}"]`)).toHaveClass(/is-collapsed/);
  }

  const swap = sheet.locator('[data-ux-kind="swap"]');
  const scenario = sheet.locator('[data-ux-kind="scenario"]');
  const rebalance = sheet.locator('[data-ux-kind="rebalance"]');

  // The illustrated three-step guide must actually navigate to its module.
  await guide.locator('[data-vpu-guide="scenario"]').click();
  await expect(scenario).not.toHaveClass(/is-collapsed/);
  await guide.locator('[data-vpu-guide="swap"]').click();
  await expect(swap).not.toHaveClass(/is-collapsed/);
  await expect(scenario).toHaveClass(/is-collapsed/);

  await swap.click({ position: { x: 24, y: 24 } });
  await expect(swap).not.toHaveClass(/is-collapsed/);

  await scenario.click({ position: { x: 24, y: 24 } });
  await expect(scenario).not.toHaveClass(/is-collapsed/);
  await expect(swap).toHaveClass(/is-collapsed/);

  await rebalance.locator(':scope > [data-collapse-toggle]').click();
  await expect(rebalance).not.toHaveClass(/is-collapsed/);
  await expect(scenario).toHaveClass(/is-collapsed/);

  await expect(sheet.locator('[data-ux-kind="map"]')).toHaveClass(/vpu-support-start/);
  await expect(sheet.locator('[data-ux-kind="overlap"]')).toBeHidden();
  await sheet.locator('[data-vpu-tab="monitor"]').click();
  await expect(sheet.locator('[data-ux-kind="overlap"]')).toBeVisible();
  await expect(sheet.locator('[data-ux-kind="overlap"]')).toHaveClass(/is-collapsed/);
  await sheet.locator('[data-ux-kind="overlap"] > [data-collapse-toggle]').click();
  await expect(sheet.locator('[data-ux-kind="overlap"]')).not.toHaveClass(/is-collapsed/);
  await expect(sheet.locator('#e2eBaseHoldings')).toBeHidden();

  await sheet.locator('[data-vpu-exit]').click();
  await expect(sheet.locator('#e2eBaseHoldings')).toBeVisible();
  await expect(sheet.locator('.vpu-tabs-shell')).toBeVisible();
  await expect(sheet.locator('[data-vpu-tab="positions"]')).toHaveAttribute('aria-selected','true');
  await sheet.locator('[data-vpu-tab="optimize"]').click();
  await expect(sheet.locator('#e2eBaseHoldings')).toBeHidden();

  expect(pageErrors, `Browser page errors: ${pageErrors.join(' | ')}`).toEqual([]);
});
