. "$PSScriptRoot\ProjectPython.ps1"
Invoke-ProjectPython -c "import sys,os,unittest;sys.path.insert(0,os.getcwd());unittest.main(module=None,argv=['tests','test_desk','test_task_filter','test_dafeiyu','test_accounts','test_reply','test_project_ai','test_vision_extra','test_capture_extra','test_ledger_extra','test_period','test_groups','test_personal_tasks','test_revisions','test_board_inbox','test_board_delivery','test_cloud_key','test_twin','test_wx_memory','test_shadow_reply'],verbosity=2)"
Invoke-ProjectPython -c "import runpy,sys,os;sys.path.insert(0,os.getcwd());sys.argv=['app.py','--test','test.log'];runpy.run_path('app.py',run_name='__main__')"
Get-Content test.log -Encoding UTF8
if((Get-Content test.log -Raw -Encoding UTF8) -notlike '*GUI OK*'){throw 'test failed'}
