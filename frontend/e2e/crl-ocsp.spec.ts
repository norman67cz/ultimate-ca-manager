import { readFileSync } from 'node:fs'
import { test, expect, createCA, issueCert, derHasSerial, pemBody } from './support/fixtures'

// A CA opens its detail from its name in the list (the mockup's module list and dock)
const crlPath = (ca) => `/api/v2/crl/${ca.id}`
const isCrlRequest = (request, ca) => request.method() === 'GET'
  && new URL(request.url()).pathname === crlPath(ca)

const openCa = async (page, ca, hasCRL) => {
  await expect(() => page.goto('/crl-ocsp')).toPass({ timeout: 15000 })
  await page.getByRole('searchbox').fill(ca.common_name)
  // The action exists before the detail GET has settled. With an existing CRL that
  // response adds Download beside it, which can move the target during a click.
  const detail = page.waitForResponse((response) => isCrlRequest(response.request(), ca))
  const [, response] = await Promise.all([
    page.getByRole('main').getByRole('button', { name: new RegExp(`^${ca.common_name}$`) }).first().click(),
    detail,
  ])
  const panel = page.getByRole('complementary').filter({ hasText: ca.common_name })
  expect(response.ok(), `CRL detail for CA ${ca.id}: HTTP ${response.status()}`).toBe(true)
  const body = await response.json()
  if (hasCRL) {
    expect(body.data?.ca_id).toBe(ca.id)
    expect(body.data?.crl_pem).toBeTruthy()
    await expect(panel.getByRole('button', { name: 'Download', exact: true })).toBeVisible()
  } else {
    expect(body).toEqual({})
    await expect(panel.getByRole('button', { name: 'Download', exact: true })).toHaveCount(0)
  }
  return panel
}

const regenerateFromScreen = async (page, panel, ca, verifyResult) => {
  const path = `${crlPath(ca)}/regenerate`
  const posts = []
  const failed = []
  const onRequest = (request) => {
    if (request.method() === 'POST' && /\/api\/v2\/crl\/\d+\/regenerate$/.test(new URL(request.url()).pathname)) {
      posts.push(new URL(request.url()).pathname)
    }
  }
  const onFailed = (request) => {
    if (request.method() === 'POST' && /\/api\/v2\/crl\/\d+\/regenerate$/.test(new URL(request.url()).pathname)) {
      failed.push(new URL(request.url()).pathname)
    }
  }
  page.on('request', onRequest)
  page.on('requestfailed', onFailed)
  try {
    const responsePromise = page.waitForResponse((response) => response.request().method() === 'POST'
      && /\/api\/v2\/crl\/\d+\/regenerate$/.test(new URL(response.url()).pathname))
    const [, response] = await Promise.all([
      panel.getByRole('button', { name: 'Regenerate CRL' }).click(), responsePromise,
    ])
    expect(new URL(response.url()).pathname).toBe(path)
    expect(response.ok(), `CRL regeneration for CA ${ca.id}: HTTP ${response.status()}`).toBe(true)
    await verifyResult()
    expect(posts, `CRL regeneration browser requests for CA ${ca.id}`).toEqual([path])
    expect(failed, `Failed CRL regeneration requests for CA ${ca.id}`).toEqual([])
  } catch (error) {
    throw new Error(`CRL regeneration for CA ${ca.id}: observed POST paths ${JSON.stringify(posts)}, failed paths ${JSON.stringify(failed)}; ${error}`)
  } finally {
    page.off('request', onRequest)
    page.off('requestfailed', onFailed)
  }
}

test('a CRL generated on screen is published for the CA', async ({ page, api }) => {
  const ca = await createCA(api)
  expect(await api.get(`/crl/${ca.id}`)).toBeFalsy()
  const panel = await openCa(page, ca, false)
  await regenerateFromScreen(page, panel, ca, async () => {
    await expect.poll(async () => (await api.get(`/crl/${ca.id}`))?.crl_number).toBe(1)
  })
  await expect(panel.getByText(/No CRL/)).toHaveCount(0)
})

test('OCSP switched on for a CA on screen is stored', async ({ page, api }) => {
  const ca = await createCA(api)
  expect(ca.ocsp_enabled).toBe(false)
  const panel = await openCa(page, ca, false)
  await panel.getByRole('tab', { name: 'OCSP' }).click()
  await panel.getByRole('checkbox', { name: 'Answer OCSP for this authority' }).click()
  await expect.poll(async () => (await api.get(`/cas/${ca.id}`)).ocsp_enabled).toBe(true)
})

test('a certificate revoked on screen is counted by the CRL regenerated on screen, and that CRL downloads', async ({ page, api }) => {
  const ca = await createCA(api)
  const cert = await issueCert(api, ca.id)
  await page.goto('/certificates')
  await page.getByRole('main').getByRole('searchbox').fill(cert.common_name)
  await page.getByRole('main').getByRole('button', { name: cert.common_name, exact: true }).click()
  const inspector = page.locator('#inspector')
  await inspector.getByRole('button', { name: `Other actions for ${cert.common_name}` }).click()
  await page.getByTestId('action-menu').getByRole('menuitem', { name: 'Revoke the certificate…', exact: true }).click()
  const revoke = page.getByRole('dialog', { name: 'Revoke this certificate?' })
  await revoke.getByRole('button', { name: 'Revoke', exact: true }).click()
  await expect(revoke).toBeHidden()
  await expect.poll(async () => (await api.get(`/certificates/${cert.id}`)).revoked).toBe(true)

  // The CRL the screen regenerates is the next one, and the panel says what it lists
  const before = (await api.get(`/crl/${ca.id}`))?.crl_number || 0
  const panel = await openCa(page, ca, before > 0)
  await regenerateFromScreen(page, panel, ca, async () => {
    await expect.poll(async () => (await api.get(`/crl/${ca.id}`))?.crl_number).toBe(before + 1)
  })
  const crl = await api.get(`/crl/${ca.id}`)
  expect(crl.revoked_count).toBe(1)
  await expect(panel.getByText(`CRL no. ${crl.crl_number} lists 1 revoked certificate.`)).toBeVisible()
  await expect(panel.locator('.row', { has: page.locator('dt', { hasText: /^Revoked Certificates$/ }) }).locator('dd')).toHaveText('1')

  // The file downloaded is that CRL, the revoked serial in it
  const download = page.waitForEvent('download')
  await panel.getByRole('button', { name: 'Download', exact: true }).click()
  const file = await download
  expect(file.suggestedFilename()).toMatch(/\.crl$/)
  const text = readFileSync(await file.path(), 'utf8')
  expect(pemBody(text)).toEqual(pemBody(crl.crl_pem))
  expect(derHasSerial(pemBody(text), BigInt(cert.serial_number).toString(16))).toBe(true)
})
