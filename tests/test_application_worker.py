"""Full application smoke test, isolated from .env and production databases."""
import subprocess
import sys
import unittest


class ApplicationWorkerTest(unittest.TestCase):
    def test_real_application_routes_and_cookie_free_worker(self):
        script = r'''
import os, time
from unittest.mock import patch
from types import SimpleNamespace
os.environ['DATABASE_URL']='sqlite:///:memory:'
os.environ['WORKER_KEY']='integration-test-key-01234567890123456789'
os.environ['SECRET_KEY']='isolated-test-session-key'
os.environ['RAILWAY_ENVIRONMENT']='test'
os.environ['HISTORY_INTERVAL_SECONDS']='3600'
with patch('dotenv.load_dotenv',return_value=False):
    import app as module
with module.app.app_context():
    legacy=module.PortfolioHistory(date=module.utcnow(),total_value=200,btc=2,actual_btc=2)
    module.db.session.add(legacy)
    module.db.session.commit()
client=module.app.test_client()
manifest=client.get('/static/portfolio.webmanifest')
assert manifest.status_code==200 and manifest.json['display']=='standalone'
for icon in manifest.json['icons']:
    assert client.get(icon['src']).mimetype=='image/png'
assert client.get('/static/img/portfolio-180.png').mimetype=='image/png'
assert b'apple-touch-icon' in client.get('/login').data
assert client.get('/health').status_code==200
assert client.get('/history/composition').status_code==302
assert client.get('/experimental-portfolio').status_code==302
assert client.get('/api/experimental/kraken-portfolio').status_code==302
assert client.get('/new-portfolio/history/summary').status_code==302
assert client.get('/new-portfolio/history').status_code==302
assert client.get('/new-portfolio/worker_status').status_code==302
assert client.post('/api/new-portfolio/manual',json={}).status_code==302
assert client.post('/worker_api/new-portfolio-snapshot',json={'slot':int(time.time())//3600*3600}).status_code==401
routes={rule.rule for rule in module.app.url_map.iter_rules()}
for path in ['/portfolio','/history/summary','/add_history','/edit_portfolio','/worker_api/snapshot','/api/add_coin','/api/update_coin','/api/remove_source','/debug_db','/initialize_bitcoin_data','/api/update_zerion_data']:
    assert path not in routes, path
with module.app.app_context():
    assert module.PortfolioHistory.query.count()==1

# Exercise authenticated UI endpoints without real Google OAuth in this isolated test.
with module.app.app_context():
    user=module.User(email='martin.schaerer@gmail.com',name='Test')
    module.db.session.add(user);module.db.session.commit();uid=user.id
    assert module.migrate_legacy_history_if_unambiguous()==1
    assert module.migrate_legacy_history_if_unambiguous()==0
    migrated=module.NewPortfolioHistory.query.filter(module.NewPortfolioHistory.legacy_history_id.isnot(None)).order_by(module.NewPortfolioHistory.legacy_history_id).all()
    assert len(migrated)==1 and migrated[0].slot<0
    assert (migrated[0].total_value,migrated[0].btc,migrated[0].actual_btc)==(200,2,2)
with patch.object(module.google,'authorize_access_token',return_value={}), patch.object(module.google,'get') as info:
    info.return_value.json.return_value={'email':'martin.schaerer@gmail.com'}
    signed=client.get('/login/google/callback')
cookie=client.get_cookie('session')
assert signed.location=='/' and cookie.secure and cookie.http_only and cookie.same_site=='Lax'
assert abs(cookie.expires.timestamp()-time.time()-90*86400)<5
reopened=module.app.test_client()
reopened.set_cookie('session',cookie.value)
page=reopened.get('/')
assert page.status_code==200 and page.cache_control.no_store
assert 'Expires=' in page.headers['Set-Cookie']
assert reopened.get('/logout').status_code==302 and reopened.get_cookie('session') is None
assert reopened.get('/').status_code==302
with patch('app.kraken_portfolio.read',return_value={'positions':[],'known_value_usd':0,'total_value_usd':0,'unpriced_assets':[],'complete':True,'as_of':'2026-09-01T00:00:00+00:00'}):
    assert client.get('/experimental-portfolio').status_code==200
    assert client.post('/api/new-portfolio/manual',json={'coin_id':'bitcoin','origin':'Ledger','amount':0,'apy':4}).status_code==400
    added=client.post('/api/new-portfolio/manual',json={'coin_id':'bitcoin','origin':'Ledger','amount':1.5,'apy':4})
    assert added.status_code==201,added.json
    manual_quotes={'bitcoin':{'usd':100,'image':'btc.png','status':'fresh'}}
    with patch('price_data.prices.read',return_value=manual_quotes):
        kraken=client.get('/api/experimental/kraken-portfolio')
        new_overview=client.get('/api/new-portfolio/overview')
    assert kraken.status_code==200 and kraken.json['data']['complete'] is True
    assert kraken.json['data']['total_value_usd']==150
    assert kraken.json['data']['positions'][0]['origin']=='Ledger'
    assert new_overview.status_code==200,new_overview.json
    assert new_overview.json['data']['total_value_usd']==150
    assert new_overview.json['data']['btc_value']==1.5
    assert new_overview.json['data']['monthly_yield_usd']==0.5
    with patch('price_data.prices.read',return_value=manual_quotes):
        snapshot=client.post('/worker_api/new-portfolio-snapshot',json={'slot':int(time.time())//3600*3600},headers={'X-Worker-Key':os.environ['WORKER_KEY']})
        assert snapshot.status_code==200,snapshot.json
        repeat=client.post('/worker_api/new-portfolio-snapshot',json={'slot':int(time.time())//3600*3600},headers={'X-Worker-Key':os.environ['WORKER_KEY']})
        assert repeat.json['duplicate'] is True
        with module.app.app_context():
            module.NewPortfolioWorkerHealth.query.delete();module.db.session.commit()
        confirmed=client.post('/worker_api/new-portfolio-snapshot',json={'slot':int(time.time())//3600*3600},headers={'X-Worker-Key':os.environ['WORKER_KEY']})
        assert confirmed.json['duplicate'] is True
        assert client.get('/new-portfolio/worker_status').json['data']['last_success'] is not None
        manual=client.post('/new-portfolio/add_history',json={})
        assert manual.status_code==200 and manual.json['duplicate'] is False,manual.json
    assert client.get('/new-portfolio/history/summary').status_code==200
    assert client.get('/new-portfolio/history?range=all').status_code==200
    assert client.get('/new-portfolio/worker_status').json['data']['last_success'] is not None
    with module.app.app_context():
        assert module.NewPortfolioHistory.query.count()==3
        assert module.NewPortfolioHistory.query.filter_by(legacy_history_id=None).first().total_value==150
        assert module.NewPortfolioHistory.query.filter_by(legacy_history_id=None).first().btc==1.5
        assert module.db.session.execute(module.db.select(module.new_compositions)).first() is not None
    updated=client.patch('/api/new-portfolio/manual/'+str(added.json['id']),json={'origin':'Cold wallet','amount':2,'apy':5.5})
    assert updated.status_code==200,updated.json
    with module.app.app_context():
        saved=module.NewPortfolioEntry.query.get(added.json['id'])
        assert (saved.origin,saved.amount,saved.apy)==('Cold wallet',2,5.5)
    assert client.delete('/api/new-portfolio/manual/'+str(added.json['id'])).status_code==200
    with module.app.app_context(): assert module.NewPortfolioEntry.query.count()==0
response=client.get('/history/composition?range=all')
assert response.status_code==200
assert len(response.json['data'])==2
for row in response.json['data']:
    assert row['positions'][0]['source']=='Ledger'
    assert row['positions'][0]['amount']==1.5
    assert sum(p['value_usd'] for p in row['positions'])==row['total_value']==150
print('Full application price quality, worker and composition integration passed')
'''
        result=subprocess.run([sys.executable,'-c',script],capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

if __name__=='__main__':unittest.main()
