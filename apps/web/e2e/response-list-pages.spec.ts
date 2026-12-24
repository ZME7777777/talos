import { expect, test } from '@playwright/test';

test('event center searches on server, pages and restores tab query', async ({ page }) => {
  const reads: Array<{ resource: string; query: string; offset: number }> = [];
  await page.route('**/api/v1/**', async route => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace(/^.*\/api\/v1/, '');
    let body: unknown = [];
    if (path === '/auth/me') body = { id: 'tester', username: 'tester', role: 'SUPER_ADMIN', can_use_agent_sessions: true };
    else if (path === '/event-center/list-page') {
      const resource = url.searchParams.get('resource') ?? '';
      const query = url.searchParams.get('query') ?? '';
      const offset = Number(url.searchParams.get('offset') ?? 0);
      const limit = Math.max(1, Number(url.searchParams.get('limit') ?? 20));
      reads.push({ resource, query, offset });
      if (resource === 'spaces') body = { items: [{ id: 'space-a', name: '验收空间', status: 'PAUSED', row_version: 1 }], total: 1, next_offset: null };
      else if (resource === 'issues') body = { items: Array.from({ length: Math.min(limit, Math.max(0, 80 - offset)) }, (_, index) => { const number = offset + index + 1; return { id: `issue-${offset + index}`, issue_number: number, title: `${query || '全部'}问题-${offset + index}`, status: 'OPEN', evidence_version: 1, event_count: 2 }; }), total: 80, next_offset: offset + limit < 80 ? offset + limit : null };
      else body = { items: [], total: 0, next_offset: null };
    } else if (path.endsWith('/listener-bot')) body = { configured: true, app_id: 'cli_center', enabled: true, can_manage: true, secret_configured: true, row_version: 2 };
    else if (path.endsWith('/feishu-connection')) body = { configured: false };
    else if (path.includes('/configuration/')) body = { configuration: {}, row_version: 1 };
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  });
  await page.goto('/');
  await page.getByRole('button', { name: '事件中心', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '搜索事件池', exact: true })).toBeVisible();
  await page.getByRole('button', { name: /^问题库/ }).click();
  const search = page.getByRole('textbox', { name: '搜索问题库', exact: true });
  await expect(search).toBeVisible();
  await search.fill('数据库');
  await expect(page.getByText('数据库问题-0', { exact: true })).toBeVisible();
  await expect(page).toHaveURL(/\/event-center$/);
  await expect.poll(() => page.locator('[data-resource="issues"] .rs-rows').evaluate(element => element.scrollHeight <= element.clientHeight)).toBe(true);
  const pageOneRows = await page.locator('.rs-table-row').count();
  const pager = page.getByLabel('问题库分页', { exact: true });
  await pager.getByRole('button', { name: '下一页' }).click();
  const secondPageOffset = pageOneRows;
  const secondPageFirst = `数据库问题-${secondPageOffset}`;
  await expect(page.getByText(secondPageFirst, { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '事件池', exact: true }).click();
  await expect(page.getByRole('textbox', { name: '搜索事件池', exact: true })).toBeVisible();
  await page.getByRole('button', { name: /^问题库/ }).click();
  await expect(search).toHaveValue('数据库');
  await expect(page.getByText(secondPageFirst, { exact: true })).toBeVisible();
  await search.fill('超时');
  await expect(page.getByText('超时问题-0', { exact: true })).toBeVisible();
  expect(reads).toContainEqual({ resource: 'issues', query: '数据库', offset: secondPageOffset });
  expect(reads).toContainEqual({ resource: 'issues', query: '超时', offset: 0 });
  await expect(page.locator('.rs-rail > footer').getByRole('button', { name: '事件中心设置' })).toBeVisible();
  await expect(page.locator('.rs-head').getByRole('button', { name: '设置', exact: true })).toHaveCount(0);
  await page.locator('.rs-rail > footer').getByRole('button', { name: '事件中心设置' }).click();
  await page.getByRole('button', { name: '监听机器人', exact: true }).click();
  await expect(page.getByRole('button', { name: '配置监听机器人' })).toBeVisible();
  await page.getByRole('button', { name: '配置监听机器人' }).click();
  const dialog = page.getByRole('dialog', { name: '监听机器人' });
  await expect(dialog.getByLabel('App ID')).toHaveValue('cli_center');
  await expect(dialog.getByLabel('App Secret')).toHaveValue('');
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await page.getByRole('button', { name: '返回事件池' }).click();
  await expect(page.getByRole('textbox', { name: '搜索事件池', exact: true })).toBeVisible();
});

test('review event retries from original event dialog without reopening details', async ({ page }) => {
  let retries = 0;
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname.replace(/^.*\/api\/v1/, '');
    let body: unknown = [];
    if (path === '/auth/me') body = { id: 'tester', username: 'tester', role: 'SUPER_ADMIN', can_use_agent_sessions: true };
    else if (path === '/event-center/list-page') {
      const resource = new URL(route.request().url()).searchParams.get('resource');
      body = resource === 'spaces'
        ? { items: [{ id: 'space-a', name: '恢复空间', status: 'PAUSED', row_version: 1 }], total: 1 }
        : { items: [{ id: 'event-a', trigger_name: '测试触发器', content: '待复核告警', triage_state: 'REVIEW' }], total: 1 };
    } else if (path.endsWith('/original')) body = { original_payload: { text: '原始告警' } };
    else if (path.endsWith('/retry-triage')) { retries += 1; body = { event_id: 'event-a', triage_state: 'PENDING', already_queued: false }; }
    else if (path.endsWith('/feishu-connection')) body = { configured: false };
    else if (path.includes('/configuration/')) body = { configuration: {}, row_version: 1 };
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  });
  await page.goto('/');
  await page.getByRole('button', { name: '事件中心', exact: true }).click();
  await page.getByRole('button').filter({ hasText: '待复核告警' }).click();
  const retry = page.getByRole('button', { name: '重新分诊', exact: true });
  await expect(retry).toBeVisible();
  await retry.click();
  await expect(retry).toHaveCount(0);
  await expect(page.getByRole('status')).toContainText('已重新排队');
  expect(retries).toBe(1);
});


test('late original event response cannot replace a newer event dialog', async ({ page }) => {
  let releaseFirst!: () => void;
  const firstResponse = new Promise<void>(resolve => { releaseFirst = resolve; });
  let firstRequested!: () => void;
  const firstStarted = new Promise<void>(resolve => { firstRequested = resolve; });
  await page.route('**/api/v1/**', async route => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace(/^.*\/api\/v1/, '');
    let body: unknown = [];
    if (path === '/auth/me') body = { id: 'tester', username: 'tester', role: 'SUPER_ADMIN', can_use_agent_sessions: true };
    else if (path === '/event-center/list-page') {
      const resource = url.searchParams.get('resource');
      body = resource === 'spaces'
        ? { items: [{ id: 'space-a', name: '恢复空间', status: 'PAUSED', row_version: 1 }], total: 1 }
        : resource === 'events'
          ? { items: ['first', 'second'].map(id => ({ id, trigger_name: '测试触发器', content: `${id}告警`, triage_state: 'REVIEW' })), total: 2 }
          : { items: [], total: 0 };
    } else if (path.endsWith('/events/first/original')) {
      firstRequested();
      await firstResponse;
      body = { original_payload: { text: '过期原始消息' } };
    } else if (path.endsWith('/events/second/original')) body = { original_payload: { text: '最新原始消息' } };
    else if (path.endsWith('/feishu-connection')) body = { configured: false };
    else if (path.includes('/configuration/')) body = { configuration: {}, row_version: 1 };
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  });
  await page.goto('/');
  await page.getByRole('button', { name: '事件中心', exact: true }).click();
  await page.getByRole('button').filter({ hasText: 'first告警' }).click();
  await firstStarted;
  await page.getByRole('button').filter({ hasText: 'second告警' }).click();
  await expect(page.locator('.rs-raw-event')).toContainText('最新原始消息');
  const oldResponse = page.waitForResponse(response => response.url().endsWith('/events/first/original'));
  releaseFirst();
  await oldResponse;
  await expect(page.locator('.rs-raw-event')).toContainText('最新原始消息');
  await expect(page.locator('.rs-raw-event')).not.toContainText('过期原始消息');
});
