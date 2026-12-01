import { render, screen, within, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { expect, it, vi } from 'vitest';
import App from '../src/App';
it('navigates from overview to administrators', async () => {
 vi.stubGlobal('fetch', vi.fn(async url => { const path = new URL(url).pathname; let data;
 if (path.endsWith('/auth/login')) data = { access_token:'test' }; else if (path.endsWith('/dashboard')) data = { users:{}, total_users:0 }; else if (path.endsWith('/users/pending')) data = []; else if (path.endsWith('/alerts')) data = { unresolved:0 }; else if (path.endsWith('/administrators')) data = { items:[], total:0, page:1, page_size:25 }; else throw new Error(path);
 return new Response(JSON.stringify(data)); }));
 const user = userEvent.setup(); render(<MemoryRouter initialEntries={['/admin/login']}><App /></MemoryRouter>);
 await user.type(screen.getByLabelText('Email'), 'test@example.com'); await user.type(screen.getByLabelText('Password'), 'password'); await user.click(screen.getByRole('button', { name:'Sign in' })); await screen.findByRole('heading', { name:'User Management' });
 await user.click(screen.getByRole('link', { name:'Admin management' })); await screen.findByText('No administrators found.');
});

it('shows API errors and rejects malformed administrator data without crashing', async () => {
 let mode = 'error';
 vi.stubGlobal('fetch', vi.fn(async url => { const path = new URL(url).pathname;
 if (path.endsWith('/auth/login')) return new Response(JSON.stringify({ access_token:'test' }));
 if (path.endsWith('/users/pending')) return new Response('[]');
 if (path.endsWith('/alerts')) return new Response('{"unresolved":0}');
 if (path.endsWith('/administrators')) return mode === 'error' ? new Response(JSON.stringify({ error: { message: 'Denied' } }), { status: 401 }) : new Response('{"items":null}');
 throw new Error(path); }));
 const user = userEvent.setup(); render(<MemoryRouter initialEntries={['/admin/administrators']}><App /></MemoryRouter>);
 await user.type(screen.getByLabelText('Email'), 'test@example.com'); await user.type(screen.getByLabelText('Password'), 'password'); await user.click(screen.getByRole('button', { name:'Sign in' }));
 await screen.findByRole('alert'); expect(screen.getByRole('heading', { name:'Admin Management' })).toBeTruthy();
 mode = 'malformed'; await user.click(screen.getByRole('button', { name:'Refresh' })); await screen.findByText('Invalid administrator list response.');
});

it('submits existing creation and access actions with reauthentication', async () => {
 const calls = vi.fn(async (url, options = {}) => { const path = new URL(url).pathname; let data;
 if (path.endsWith('/auth/login')) data = { access_token:'test' }; else if (path.endsWith('/users/pending')) data = []; else if (path.endsWith('/alerts')) data = { unresolved:0 };
 else if (path.endsWith('/administrators') && options.method === 'POST') data = { id:3 };
 else if (path.endsWith('/administrators/7/revoke')) data = {};
 else if (path.endsWith('/administrators')) data = { items:[{id:1, username:'admin', email:'admin@example.com', is_active:true, created_at:'2026-12-01T00:00:00Z'}], total:1, page_size:25 };
 else throw new Error(path); return new Response(JSON.stringify(data)); });
 vi.stubGlobal('fetch', calls); vi.spyOn(window, 'confirm').mockReturnValue(true);
 const user = userEvent.setup(); render(<MemoryRouter initialEntries={['/admin/administrators']}><App /></MemoryRouter>);
 await user.type(screen.getByLabelText('Email'), 'test@example.com'); await user.type(screen.getByLabelText('Password'), 'password'); await user.click(screen.getByRole('button', { name:'Sign in' }));
 const create = (await screen.findByRole('heading', { name:'Create Administrator' })).closest('form');
 expect(within(create).getByText('Use 8 to 128 characters.')).toBeTruthy();
 await user.type(within(create).getByLabelText('Username'), 'new_admin'); await user.type(within(create).getByLabelText('Email'), 'new@example.com'); await user.type(within(create).getByLabelText('New administrator password'), 'NewPassword42!'); await user.type(within(create).getByLabelText('Confirm new administrator password'), 'Mismatch42!'); await user.type(within(create).getByLabelText('Reason'), 'Operations'); await user.type(within(create).getByLabelText('Your administrator password'), 'secret'); await user.click(within(create).getByRole('button', { name:'Show new administrator password' })); expect(within(create).getByLabelText('New administrator password').type).toBe('text'); await user.click(within(create).getByRole('button', { name:'Create Administrator' })); await screen.findByText('New administrator passwords do not match.'); expect(calls.mock.calls.some(([url, o]) => url.endsWith('/administrators') && o.method === 'POST')).toBe(false); await user.clear(within(create).getByLabelText('Confirm new administrator password')); await user.type(within(create).getByLabelText('Confirm new administrator password'), 'NewPassword42!'); await user.click(within(create).getByRole('button', { name:'Create Administrator' }));
 await screen.findByText('Administrator created. They can sign in with the configured password.'); expect(JSON.parse(calls.mock.calls.find(([url, o]) => url.endsWith('/administrators') && o.method === 'POST')[1].body)).toEqual({username:'new_admin',email:'new@example.com',reason:'Operations',current_password:'secret',new_password:'NewPassword42!'});
 const change = screen.getByRole('heading', { name:'Change Administrator Access' }).closest('form');
 await user.type(within(change).getByLabelText('Account ID'), '7'); await user.selectOptions(within(change).getByLabelText('Action'), 'revoke'); await user.type(within(change).getByLabelText('Reason'), 'Role change'); await user.type(within(change).getByLabelText('Your administrator password'), 'secret'); await user.click(within(change).getByRole('button', { name:'Apply Change' }));
 await waitFor(() => expect(calls.mock.calls.some(([url]) => url.endsWith('/administrators/7/revoke'))).toBe(true));
 expect(JSON.parse(calls.mock.calls.find(([url]) => url.endsWith('/administrators/7/revoke'))[1].body)).toEqual({current_password:'secret',reason:'Role change'});
});


it('validates and submits direct password reset without a token', async () => {
 const calls = vi.fn(async (url, options = {}) => { const path = new URL(url).pathname; let data;
 if (path.endsWith('/auth/login')) data = { access_token:'test' }; else if (path.endsWith('/users/pending')) data = []; else if (path.endsWith('/alerts')) data = { unresolved:0 };
 else if (path.endsWith('/administrators/7/reset')) data = {id:7, message:'Administrator password reset.'};
 else if (path.endsWith('/administrators')) data = { items:[], total:0, page_size:25 };
 else throw new Error(path); return new Response(JSON.stringify(data)); });
 vi.stubGlobal('fetch', calls); vi.spyOn(window, 'confirm').mockReturnValue(true);
 const user = userEvent.setup(); render(<MemoryRouter initialEntries={['/admin/administrators']}><App /></MemoryRouter>);
 await user.type(screen.getByLabelText('Email'), 'test@example.com'); await user.type(screen.getByLabelText('Password'), 'password'); await user.click(screen.getByRole('button', { name:'Sign in' }));
 const change = (await screen.findByRole('heading', { name:'Change Administrator Access' })).closest('form');
 await user.selectOptions(within(change).getByLabelText('Action'), 'reset'); await user.type(within(change).getByLabelText('Account ID'), '7'); await user.type(within(change).getByLabelText('New Password'), 'NewPassword42!'); await user.type(within(change).getByLabelText('Confirm New Password'), 'Mismatch42!'); await user.type(within(change).getByLabelText('Reason'), 'Rotation'); await user.type(within(change).getByLabelText('Your administrator password'), 'secret');
 await user.click(within(change).getByRole('button', { name:'Show new password' })); expect(within(change).getByLabelText('New Password').type).toBe('text');
 await user.click(within(change).getByRole('button', { name:'Reset Password' })); await screen.findByText('New passwords do not match.'); expect(calls.mock.calls.some(([url]) => url.endsWith('/administrators/7/reset'))).toBe(false);
 await user.clear(within(change).getByLabelText('Confirm New Password')); await user.type(within(change).getByLabelText('Confirm New Password'), 'NewPassword42!'); await user.click(within(change).getByRole('button', { name:'Reset Password' }));
 await screen.findByText('Administrator password reset successfully.');
 expect(JSON.parse(calls.mock.calls.find(([url]) => url.endsWith('/administrators/7/reset'))[1].body)).toEqual({current_password:'secret',reason:'Rotation',new_password:'NewPassword42!'});
 expect(screen.queryByText('One-time Setup Token')).toBeNull();
});
