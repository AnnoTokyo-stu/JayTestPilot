// Run only against a trusted, isolated TDesign checkout.
const fs = require('node:fs')
const path = require('node:path')
const assert = require('node:assert/strict')
const { setTimeout: delay } = require('node:timers/promises')
const [mode, root, scenario, out] = process.argv.slice(2)
assert(['local', 'devtools'].includes(mode))
assert(['positive', 'fault', 'replay'].includes(scenario))
assert.equal(require(path.resolve(root, 'package.json')).name,'@tencent/tdesign-miniprogram-starter-retail')
fs.mkdirSync(out, {recursive:true})
const log = (event, data) => fs.appendFileSync(path.join(out,'events.jsonl'),
  JSON.stringify({at:new Date(),mode,scenario,event,data})+'\n')

function localCart() {
  const read = file => fs.readFileSync(path.resolve(root,file),'utf8')
  const mock = require(path.resolve(root,'utils/mock.js'))
  const generate = new Function('mockIp','mockReqId',
    read('model/cart.js').replace(/^import .*$/gm,'').replace('export function','function')+
    '\nreturn genCartGroupData')(mock.mockIp,mock.mockReqId)
  let page
  new Function('Page','fetchCartGroupData','Dialog','Toast',
    read('pages/cart/index.js').replace(/^import .*$/gm,''))(
      p => {page=p}, async () => generate(), {confirm:async()=>true}, () => {})
  page.setData = change => Object.assign(page.data, change)
  page.onLoad()
  return {data:async()=>page.data, callMethod:(name,arg)=>page[name](arg)}
}

async function until(read) {
  const end=Date.now()+15000
  do {
    const result=await read()
    if(result) return result
    await delay(150)
  } while(Date.now()<end)
  throw Error('page state timeout')
}
const rows = async page => (await page.data()).cartGroupData?.storeGoods
  .flatMap(s=>s.promotionGoodsList.flatMap(a=>a.goodsPromotionList))
const target = items => items?.find(g=>g.spuId==='12')
// Wait for the dialog animation to settle before preserving evidence.
async function stableFrame(file) {
  let previous
  const frame=await until(async()=>{
    const next=await mp.screenshot()
    if(previous===next && next) return next
    previous=next
  })
  fs.writeFileSync(path.join(out,file),frame,'base64')
}
let mp
async function reset() {
  const page=mp ? await mp.reLaunch('/pages/cart/index') : localCart()
  if(mp) await until(()=>page.$('.gap'))
  const goods=await until(async()=>target(await rows(page)))
  assert.equal(goods.quantity,1)
  log('initial',{sku:goods.skuId,quantity:goods.quantity})
  return {page,goods}
}
async function run() {
  if(mode==='devtools') {
    mp=await require('miniprogram-automator').connect({wsEndpoint:'ws://127.0.0.1:19420'})
  }
  try {
    if(mp) {
      const detail=await mp.reLaunch('/pages/goods/details/index?spuId=12')
      log('title',await until(async()=> (await detail.$('.goods-name'))?.text()))
      await mp.screenshot({path:path.join(out,'detail.png')})
      const addButton=await until(async()=>{
        for(const card of await detail.$$('.goods-details-card')){
          const button=await card.$('.bar-separately')
          if(button) return button
        }
      })
      await addButton.tap()
      await until(async()=> (await detail.data()).isSpuSelectPopupShow)
      const popup=await until(()=>detail.$('#goodsSpecsPopup'))
      await until(()=>popup.$('.single-confirm-btn'))
      log('skuPopup',true)
      await mp.screenshot({path:path.join(out,'sku.png')})
      const choices=await popup.$$('.popup-sku-row__item')
      assert.equal(choices.length,5)
      await choices[0].tap()
      await until(async()=> (await popup.$$('.popup-sku-row__item--active')).length===1)
      await (await popup.$$('.popup-sku-row__item'))[2].tap()
      await until(async()=> (await detail.data()).isAllSelectedSku)
      assert.equal((await detail.data()).buyType,2)
      await (await popup.$('.single-confirm-btn')).tap()
      const toast=await detail.$('#t-toast')
      await until(async()=> (await toast.data()).message==='点击加入购物车')
      log('addCart','点击加入购物车')
      await mp.screenshot({path:path.join(out,'added.png')})
      await (await popup.$('.popup-close')).tap()
      await until(async()=>!(await detail.data()).isSpuSelectPopupShow)
    }
    const {page,goods}=await reset()
    const before=(await rows(page)).length
    if(mp) {
      assert.equal((await rows(page))[0].skuId,goods.skuId)
      await mp.screenshot({path:path.join(out,'initial.png')})
    }
    const dispatch=async (method,detail)=>mp ? mp.evaluate((name,payload)=>{
      const current=getCurrentPages().pop()
      if(current.route!=='pages/cart/index') throw Error('unexpected route')
      current[name]({detail:payload})
    },method,detail) : page.callMethod(method,{detail})
    await dispatch('onQuantityChange',{goods,quantity:2})
    const actual=await until(async()=> {
      const qty=target(await rows(page))?.quantity
      return qty!==1 && qty
    })
    const expected=scenario==='fault'?3:2
    log('quantity',{expected,actual})
    if(mp) await mp.screenshot({path:path.join(out,'quantity.png')})
    assert.equal(actual,expected)
    await dispatch('onGoodsDelete',{goods})
    if(mp) {
      const dialog=await until(()=>page.$('#t-dialog'))
      await until(async()=> (await dialog.data()).visible)
      await stableFrame('confirm.png')
      await mp.evaluate(()=>getCurrentPages().pop().selectComponent('#t-dialog').onConfirm())
    }
    await until(async()=>{
      const items=await rows(page)
      return items && !target(items) && items.length===before-1
    })
    log('removed',{sku:goods.skuId,before,after:(await rows(page)).length})
    if(mp) await stableFrame('removed.png')
  } catch(error) {
    log('failure',error.stack)
    if(mp) await mp.screenshot({path:path.join(out,'failure.png')})
    throw error
  } finally {
    try {
      await reset()
      if(mp) await stableFrame('reset.png')
      log('reset',true)
    }
    finally { if(mp) await mp.disconnect() }
  }
}
run().catch(error=>{ console.error(error.stack); process.exitCode=1 })
