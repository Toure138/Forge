import { expect, it } from 'vitest'
import { connectionAddressOf } from './connectionAddress'

it.each([
  [
    ' postgresql://lecture:p%40ss@DB.acme.test/boutique?sslmode=require ',
    { kind: 'postgresql', host: 'db.acme.test:5432', database: 'boutique', username: 'lecture', password: 'p@ss' },
  ],
  [
    'postgres://postgres.abc:mot@aws-0-eu.pooler.supabase.com:6543/postgres',
    { kind: 'supabase', host: 'aws-0-eu.pooler.supabase.com:6543', database: 'postgres', username: 'postgres.abc', password: 'mot' },
  ],
  ['mysql://a:b@c/d', null],
  ['postgresql://', null],
  ['postgresql://a:%zz@c/d', null],
  ['db.acme.test:5432', null],
])('%s', (text, expected) => {
  expect(connectionAddressOf(text)).toEqual(expected)
})
