import sys,runpy,tempfile,time,ctypes,os,json,unittest
from pathlib import Path
from unittest.mock import patch
HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "src"
sys.path.insert(0, str(SRC))
ctypes.windll.user32.SetProcessDPIAware()
ui=runpy.run_path(str(SRC / 'FileSorter.pyw'))
a=ui['Desktop']()
a.attributes('-alpha',0)
a.deiconify()
errors=[]
a.report_callback_exception=lambda *args:errors.append(args)
a.update()
class GUI(unittest.TestCase):
 def setUp(self):
    t=tempfile.TemporaryDirectory(dir=HERE)
    self.addCleanup(t.cleanup)
    self.r=Path(t.name).resolve()/'测试 目录'
    self.r.mkdir()
    for obj,name,value in [('filedialog','askdirectory',str(self.r)),('messagebox','askokcancel',True),('messagebox','showerror',None),('messagebox','showinfo',None)]:
        m=patch.object(ui[obj],name,return_value=value)
        setattr(self,name,m.start());self.addCleanup(m.stop)
 def wait(self):
    deadline=time.monotonic()+12
    while a.busy and time.monotonic()<deadline:
        a.update();time.sleep(.007)
    a.update()
    self.assertFalse(a.busy)
    self.assertFalse(errors,errors)
 def click(self,b,err=None):
    self.showerror.reset_mock()
    self.assertEqual(b.cget('state'),'normal')
    b.invoke();self.wait()
    if err is None:self.showerror.assert_not_called()
    else:
        self.showerror.assert_called_once()
        self.assertIn(err,str(self.showerror.call_args))
 def put(self,n,data=b'abc'):
    p=self.r/n;p.parent.mkdir(exist_ok=True);p.write_bytes(data);return p
 def snap(self):
    return {p.relative_to(self.r):p.read_bytes() if p.is_file() else None for p in self.r.rglob('*')}
 def batch(self):
    self.put('a.pdf');self.put('b.jpg');self.click(a.choose);self.click(a.start)
 def same(self,p):
    st=p.stat();p.write_bytes(b'xyz');os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns))
    self.assertEqual((st.st_ino,st.st_size,st.st_mtime_ns),(p.stat().st_ino,p.stat().st_size,p.stat().st_mtime_ns))
 def test_settled_pending_cannot_bypass_newer_v4(self):
    from unittest.mock import Mock
    from core.auth_v4 import sign_new
    from core.history_v4 import Entry
    core=ui['core']
    self.put('样本.txt')
    rows=list(core.preview(self.r))
    with core.directory_lock(self.r) as guard:
        guard.prepare(core.snapshot(self.r,rows))
        pending,_=core.record(self.r,rows,guard)
    newer=self.put('另一份.txt')
    batch=f"batch-{int(pending.stem.split('-')[1])+1:020d}"
    entry=Entry((newer.name,),('文档',newer.name),core.FileIdentity(*core.fingerprint(newer)))
    store=Mock()
    store.read.return_value=bytes(range(32))
    raw=sign_new(batch=batch,platform='windows',root=core.directory_id(self.r),files=(entry,),store=store)
    self.put(f'.filesorter/{batch}.v4.json',raw)
    (self.r/'文档').mkdir()
    newer.rename(self.r/'文档'/newer.name)
    before=self.snap()
    self.click(a.choose,'v4')
    self.assertEqual(a.start.cget('state'),'disabled')
    self.askokcancel.assert_not_called()
    self.assertEqual(self.snap(),before)
 def test_uncertain_move_preserves_full_pending_plan(self):
    self.put('one.txt');self.put('two.txt')
    self.click(a.choose)
    core=ui['core']
    original=core.move_one
    def uncertain(*args):
        original(*args)
        raise ui['MoveUncertain']('移动后核验失败')
    with patch.object(core,'move_one',side_effect=uncertain):
        self.click(a.start,'移动后核验失败')
    logs=list((self.r/'.filesorter').iterdir())
    self.assertEqual([p.suffix for p in logs],['.pending'])
    self.assertEqual(len(json.loads(logs[0].read_bytes())['files']),2)
    self.assertEqual(len(core.review(self.r,True)[0]),1)
 def test_native_icons(self):
    from ctypes import wintypes
    user=ctypes.WinDLL('user32')
    user.GetParent.argtypes=[wintypes.HWND]
    user.GetParent.restype=wintypes.HWND
    user.SendMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
    user.SendMessageW.restype=ctypes.c_ssize_t
    hwnd=user.GetParent(a.winfo_id())
    self.assertEqual(len(a.native_icons),2)
    self.assertEqual([user.SendMessageW(hwnd,0x007f,i,0) for i in (0,1)],a.native_icons)
 def test_about(self):
    core=ui['core']
    self.assertIn(core.VERSION,a.title())
    self.click(a.choose)
    before=(a.path.get(),a.plan,self.snap())
    with patch.object(core,'PROJECT_URL',None),patch('webbrowser.open') as browser:
        a.about_button.invoke()
        d=a.about_window
        try:
            d.attributes('-alpha',0);a.update()
            self.assertIs(a.show_about(),d)
            self.assertIs(a.grab_current(),d)
            self.assertTrue(d.project_button.instate(['disabled']))
            d.project_button.invoke()
            browser.assert_not_called()
            self.assertLessEqual(d.winfo_reqwidth(),a.winfo_width())
            self.assertLessEqual(d.winfo_reqheight(),a.winfo_height())
            def labels(widget):
                for child in widget.winfo_children():
                    if child.winfo_class()=='Label':yield child.cget('text')
                    yield from labels(child)
            text=' '.join(labels(d))
            for item in (core.AUTHOR,core.VERSION,core.LICENSE_STATUS):
                self.assertIn(item,text)
        finally:d.destroy()
    self.assertIsNone(a.grab_current())
    self.assertEqual(before,(a.path.get(),a.plan,self.snap()))
 def test_project_button(self):
    url='https://github.com/GinkgoCode/FileSorter'
    self.assertEqual(ui['core'].PROJECT_URL,url)
    with patch('webbrowser.open',return_value=True) as browser:
        d=a.show_about()
        try:
            d.attributes('-alpha',0);a.update()
            browser.assert_not_called()
            d.project_button.invoke()
            browser.assert_called_once_with(url)
        finally:d.destroy()
 def test_long_paths(self):
    a.geometry('%dx%d'%a.minsize());a.update()
    name='报告及附件'*9+'.txt'
    self.put(name);self.click(a.choose)
    # Exercise both display modes regardless of the checkout directory length.
    width=a.path_label.winfo_width()-a.px(10)
    font=a.font(16)
    short=Path('C:/')/self.r.name
    self.assertLessEqual(font.measure(str(short)),width)
    long=short
    while font.measure(str(long))<=width:
        long=long.parent/'示例目录'/long.name
    try:
        for folder in (short,long):
            with self.subTest(folder=folder),patch.object(a,'folder',folder):
                a.update_path()
                shown=a.path.get()
                if folder==short:
                    self.assertEqual(shown,str(short))
                else:
                    self.assertIn('…',shown)
                    self.assertTrue(shown.endswith(folder.name))
                    self.assertLessEqual(font.measure(shown),width)
                self.assertEqual(a.full_paths(None),str(folder))
    finally:
        a.update_path()
    self.assertEqual(a.full_paths(None),str(self.r))
    self.assertEqual(a.row_at(a.px(42)),0)
    d=a.details(0)
    try:
        d.attributes('-alpha',0);a.update()
        content=next(c for c in d.winfo_children() if c.winfo_class()=='Text').get('1.0','end-1c')
        self.assertIn(str(self.r/name),content)
        self.assertIn(str(self.r/'文档'/name),content)
    finally:d.destroy()
    self.click(a.start);self.click(a.undo)
    self.assertIn(str(self.r/name),a.full_paths(0))
    self.click(a.start);self.assertEqual((self.r/name).read_bytes(),b'abc')
 def test_hover_paths(self):
    self.put('示例.pdf');self.click(a.choose)
    a.table.event_generate('<Motion>',x=10,y=a.px(48))
    self.assertIsNotNone(a.tip_timer)
    time.sleep(.45);a.update()
    self.assertIsNotNone(a.tip)
    self.assertIn(str(self.r/'文档/示例.pdf'),a.tip.winfo_children()[0].cget('text'))
    a.table.event_generate('<Leave>');a.update()
    self.assertIsNone(a.tip)
 def test_empty(self):
    self.click(a.choose);self.assertEqual(a.start.cget('state'),'disabled');self.click(a.undo);self.assertFalse(self.snap())
 def test_busy_directory(self):
    self.put('doc.txt');self.click(a.choose);before=self.snap()
    with ui['core'].directory_lock(self.r):
        self.click(a.start,'其他 FileSorter')
        self.assertEqual(before,self.snap())
    self.click(a.refresh);self.click(a.start);self.click(a.undo);before=self.snap()
    with ui['core'].directory_lock(self.r):
        self.click(a.start,'其他 FileSorter')
        self.assertEqual(before,self.snap())
    self.click(a.undo);self.click(a.start)
    self.assertTrue((self.r/'doc.txt').is_file())
 def test_cancel(self):
    self.put('a.txt');self.click(a.choose);s=self.snap()
    self.askdirectory.return_value='';self.click(a.choose);self.assertEqual(a.folder,self.r)
    self.askokcancel.return_value=False;self.click(a.start);self.assertEqual(s,self.snap())
 def test_confirm_cancel_restore(self):
    self.batch();s=self.snap();self.click(a.undo);self.askokcancel.return_value=False;self.click(a.start);self.assertEqual(s,self.snap())
 def test_busy(self):
    self.put('a.jpg');self.click(a.choose)
    a.start.invoke();a.update_idletasks()
    busy=a.busy and all(b.cget('state')=='disabled' for b in a.buttons)
    mapped=a.progress.winfo_ismapped()
    if a.busy:a.close_window()
    self.wait();self.assertTrue(busy and mapped);self.showinfo.assert_called_once()
    self.assertFalse(a.progress.winfo_ismapped())
 def test_conflict_after_preview(self):
    self.batch();self.click(a.undo);self.put('b.jpg',b'new');s=self.snap();self.click(a.start,'占用');self.assertEqual(s,self.snap())
 def test_edited_undo(self):
    self.batch();self.same(self.r/'图片/b.jpg');s=self.snap();self.click(a.undo,'修改');self.assertEqual(s,self.snap())
 def test_lost(self):
    self.batch();(self.r/'图片/b.jpg').rename(self.r/'elsewhere');s=self.snap();self.click(a.undo,'丢失');self.assertEqual(s,self.snap())
 def test_stale(self):
    self.put('x.jpg');self.click(a.choose);self.put('图片/x.jpg');s=self.snap();self.click(a.start,'重新预览');self.assertEqual(s,self.snap())
 def test_same_metadata_before_sort(self):
    p=self.put('a.jpg');self.click(a.choose);self.same(p);s=self.snap()
    self.click(a.start,'重新预览');self.assertEqual(s,self.snap())
 def test_locked_first(self):
    self.batch();p=self.put('c.txt');self.click(a.refresh)
    with p.open('rb'):self.click(a.start,'已移动 0')
    self.assertIn('上一批',self.showerror.call_args.args[1])
    self.assertIn('占用',self.showerror.call_args.args[1])
    self.click(a.undo);self.click(a.start)
    for n in ['a.pdf','b.jpg','c.txt']:self.assertEqual((self.r/n).read_bytes(),b'abc')
 def test_lock_second(self):
    self.put('a.jpg');p=self.put('b.mp3');self.click(a.choose)
    with p.open('rb'):self.click(a.start,'已移动 1')
    self.click(a.undo);self.assertEqual(len(a.rows),1);self.click(a.start);self.assertTrue((self.r/'a.jpg').exists() and p.exists())
 def test_restore_retry(self):
    self.batch();self.click(a.undo)
    with (self.r/'图片/b.jpg').open('rb'):self.click(a.start,'已移动 1')
    self.assertIn('只确认仍待恢复',self.showerror.call_args.args[1])
    self.click(a.undo);self.assertEqual(len(a.rows),1);self.click(a.start);self.assertTrue((self.r/'b.jpg').exists())
 def test_reopen_interrupted_batch_requires_confirmation(self):
    self.put('a.jpg');p=self.put('b.mp3');self.click(a.choose)
    with p.open('rb'):self.click(a.start,'已移动 1')
    before=self.snap()
    self.click(a.choose)
    self.assertTrue(a.restoring)
    self.assertEqual(a.start.cget('text'),'确认恢复')
    self.assertIn('待恢复 1',a.status.cget('text'))
    self.askokcancel.return_value=False
    self.click(a.start)
    self.assertIn('本次只恢复清单',self.askokcancel.call_args.args[1])
    self.assertEqual(self.snap(),before)
    self.askokcancel.return_value=True
    self.click(a.start)
    self.assertEqual((self.r/'a.jpg').read_bytes(),b'abc')
    self.assertEqual(p.read_bytes(),b'abc')
    self.click(a.refresh)
    self.assertFalse(a.restoring)
 def test_badlog(self):
    self.batch();p=next((self.r/'.filesorter').glob('*.json'))
    data=json.loads(p.read_text(encoding='utf8'));data['version']=1;data.pop('checksum')
    for item in data['files']:item[2].pop()
    p.write_text(json.dumps(data));s=self.snap();self.click(a.undo,'旧版');self.assertEqual(s,self.snap())
    p.write_text('{');s=self.snap();self.click(a.undo,'');self.assertEqual(s,self.snap())
 def test_record_damage_after_preview(self):
    self.batch();self.click(a.undo)
    p=next((self.r/'.filesorter').glob('*.json'))
    data=json.loads(p.read_text(encoding='utf8'))
    data['files'].pop()
    p.write_text(json.dumps(data),encoding='utf8')
    before=self.snap();self.click(a.start,'完整性')
    self.assertIn('请勿手改记录',self.showerror.call_args.args[1])
    self.assertEqual(self.snap(),before)
    self.assertEqual(a.start.cget('state'),'disabled')
 def test_damaged_latest_blocks_new_batch(self):
    self.batch()
    path=next((self.r/'.filesorter').glob('*.json'))
    path.write_bytes(path.read_bytes()[:-1])
    self.put('新增.txt')
    before=self.snap()
    self.click(a.choose,'记录')
    self.assertEqual(a.start.cget('state'),'disabled')
    self.assertEqual(self.snap(),before)
 def test_record_damaged_after_sort_preview(self):
    self.batch()
    self.put('新增.txt')
    self.click(a.refresh)
    path=next((self.r/'.filesorter').glob('*.json'))
    path.write_bytes(path.read_bytes()[:-1])
    before=self.snap()
    self.click(a.start,'记录')
    self.assertEqual(self.snap(),before)
 def test_v2_restore(self):
    self.batch()
    p=next((self.r/'.filesorter').glob('*.json'))
    data=json.loads(p.read_text(encoding='utf8'))
    data.pop('checksum');data['version']=2
    p.write_text(json.dumps(data),encoding='utf8')
    self.click(a.undo)
    self.assertIn('可信目录',a.status.cget('text'))
    self.click(a.start)
    self.assertIn('无法验证来源',self.askokcancel.call_args.args[1])
    self.assertEqual(json.loads(p.read_bytes()),data)
    for name in ('a.pdf','b.jpg'):
        self.assertEqual((self.r/name).read_bytes(),b'abc')
 def test_backup_reminder_before_sort(self):
    self.put('a.txt');self.click(a.choose)
    before=self.snap();self.askokcancel.return_value=False
    self.click(a.start)
    self.assertIn('单独备份',self.askokcancel.call_args.args[1])
    self.assertEqual(before,self.snap())
 def test_v1_after_undo_preview(self):
    self.batch();self.click(a.undo)
    p=next((self.r/'.filesorter').glob('*.json'))
    data=json.loads(p.read_text(encoding='utf8'))
    data.pop('checksum');data['version']=1
    for item in data['files']:item[2].pop()
    p.write_text(json.dumps(data),encoding='utf8')
    before=self.snap();self.click(a.start,'人工核查')
    self.assertEqual(before,self.snap())
    self.assertEqual(a.start.cget('state'),'disabled')
 def test_block(self):
    self.put('图片');self.put('a.jpg');s=self.snap();self.click(a.choose,'占用');self.assertEqual(s,self.snap())
 def test_protected_location(self):
    self.put('doc.txt');s=self.snap()
    with patch.dict(os.environ,{'ProgramData':str(self.r)}):
        self.click(a.choose,'受保护')
        self.assertEqual(a.start.cget('state'),'disabled')
        self.click(a.undo,'受保护')
    self.assertEqual(s,self.snap())
 def test_protected_files(self):
    import stat
    self.put('.env')
    p=self.put('abc.txt')
    self.click(a.choose)
    self.assertEqual([row[0] for row in a.rows],['abc.txt'])
    self.assertTrue(ctypes.windll.kernel32.SetFileAttributesW(str(p),stat.FILE_ATTRIBUTE_SYSTEM))
    s=self.snap();self.click(a.start,'重新预览');self.assertEqual(s,self.snap())
    self.click(a.refresh);self.assertFalse(a.rows)
 def test_bulk(self):
    for i in range(120):self.put(f'文件{i}.txt',bytes([i]))
    self.click(a.choose);a.geometry('%dx%d'%a.minsize());a.update();a.scroll_rows('moveto',1)
    self.assertEqual(a.offset+a.visible,120);self.assertTrue(a.scroll.winfo_ismapped())
    self.click(a.start);self.click(a.undo);self.click(a.start)
    for i in range(120):self.assertEqual((self.r/f'文件{i}.txt').read_bytes(),bytes([i]))
try:unittest.main(verbosity=2)
finally:a.destroy()
