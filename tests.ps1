. "$PSScriptRoot\ProjectPython.ps1"
Invoke-ProjectPython -c "import sys,os,unittest;sys.path.insert(0,os.getcwd());unittest.main(module=None,argv=['tests','test_desk','test_accounts','test_vision_extra','test_capture_extra','test_ledger_extra','test_groups','test_feishu_push'],verbosity=2)"
Invoke-ProjectPython -c "import runpy,sys,os;sys.path.insert(0,os.getcwd());sys.argv=['app.py','--test','test.log'];runpy.run_path('app.py',run_name='__main__')"
Get-Content test.log -Encoding UTF8
if((Get-Content test.log -Raw -Encoding UTF8) -notlike '*GUI OK*'){throw 'test failed'}
