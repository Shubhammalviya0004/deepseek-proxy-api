import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { expect, it, vi } from 'vitest';
import App from '../src/App';

it('defaults to current IST plus five minutes, rejects expired input, and submits future time in UTC', async () => {
 let now = Date.parse('2026-12-01T18:28:20Z');
 vi.spyOn(Date, 'now').mockImplementation(() => now);
 const fetchMock = vi.fn(async (url, options = {}) => {
   const path = new URL(url).pathname; let result;
   if (path.endsWith('/auth/login')) result = {access_token:'test'};
   else if (path.endsWith('/dashboard')) result = {users:{}, total_users:0};
   else if (path.endsWith('/users/pending')) result = [];
   else if (path.endsWith('/alerts')) result = {unresolved:0};
   else if (path.endsWith('/analytics/costs')) result = {estimated_totals:{}, complete_usage_without_cost:0, incomplete_or_missing_usage:0};
   else if (path.endsWith('/pricing') && options.method === 'POST') result = {id:1};
   else if (path.endsWith('/pricing')) result = {items:[], total:0};
   else throw new Error(path);
   return new Response(JSON.stringify(result));
 });
 vi.stubGlobal('fetch', fetchMock); vi.spyOn(window, 'confirm').mockReturnValue(true);
 const user = userEvent.setup(); render(<MemoryRouter initialEntries={['/admin/login']}><App /></MemoryRouter>);
 await user.type(screen.getByLabelText('Email'), 'admin@example.com'); await user.type(screen.getByLabelText('Password'), 'password'); await user.click(screen.getByRole('button', {name:'Sign in'}));
 await user.click(await screen.findByRole('link', {name:'Cost management'}));
 const form = screen.getByRole('heading', {name:'Add Future Pricing Version'}).closest('form');
 const date = within(form).getByLabelText('Effective At (IST)');
 expect(date.value).toBe('2026-12-02T00:04'); expect(date.min).toBe('2026-12-01T23:59');
 fireEvent.change(date, {target:{value:'2026-12-01T23:58'}}); expect(await within(form).findByText(/not in the past/)).toBeTruthy();
 fireEvent.submit(form); expect(fetchMock.mock.calls.some(([url, opt]) => url.endsWith('/pricing') && opt.method === 'POST')).toBe(false);
 fireEvent.change(date, {target:{value:'2026-12-02T00:04'}}); await user.type(within(form).getByLabelText('Input Price'), '0.1'); await user.type(within(form).getByLabelText('Output Price'), '0.2');
 now = Date.parse('2026-12-01T18:35:00Z'); fireEvent.submit(form);
 expect(await within(form).findByText(/not in the past/)).toBeTruthy(); expect(fetchMock.mock.calls.some(([url, opt]) => url.endsWith('/pricing') && opt.method === 'POST')).toBe(false);
 fireEvent.focus(date); expect(date.min).toBe('2026-12-02T00:05');
 fireEvent.change(date, {target:{value:'2026-12-02T00:10'}}); await user.click(within(form).getByRole('button', {name:'Save Pricing Version'}));
 await waitFor(() => expect(fetchMock.mock.calls.some(([url, opt]) => url.endsWith('/pricing') && opt.method === 'POST')).toBe(true));
 const payload = JSON.parse(fetchMock.mock.calls.find(([url, opt]) => url.endsWith('/pricing') && opt.method === 'POST')[1].body);
 expect(payload.effective_at).toBe('2026-12-01T18:40:00.000Z'); expect(payload.input_price).toBe('0.1');
});
