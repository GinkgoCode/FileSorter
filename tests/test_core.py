import unittest, tempfile, subprocess, sys, json, os, shutil
from unittest.mock import patch
from pathlib import Path
HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "src"
sys.path.insert(0, str(SRC))
import filesorter as core
from core import history, integrity
script = SRC / "filesorter.py"
class Tests(unittest.TestCase):
 def setUp(self):
    temp=tempfile.TemporaryDirectory(dir=HERE)
    self.addCleanup(temp.cleanup)
    self.r=Path(temp.name).resolve()/'测试 空格'
    self.r.mkdir()
 def put(self,name,data=b'x'):
    p=self.r/name
    p.parent.mkdir(exist_ok=True,parents=True)
    p.write_bytes(data)
    return p
 def snap(self):
    return {str(p.relative_to(self.r)):p.read_bytes() if p.is_file() else None for p in self.r.rglob('*')}
 def cli(self,*args,code=0,folder=True,exe=script):
    p=subprocess.run([sys.executable,'-B',str(exe)]+([str(self.r)] if folder else [])+list(args),capture_output=True,encoding='utf8',timeout=12)
    self.assertEqual(p.returncode,code,p.stdout+p.stderr)
    self.assertNotIn('Traceback',p.stderr)
    return p.stdout+p.stderr
 def unchanged(self,*args,**kw):
    s=self.snap()
    out=self.cli(*args,**kw)
    self.assertEqual(s,self.snap())
    return out
 def test_help(self):
    for flag in ['--yes','--undo','--dry-run','示例']: self.assertIn(flag,self.cli('--help',folder=False))
 def test_version(self):
    import filesorter
    self.assertEqual(self.unchanged('--version',folder=False).strip(),f'FileSorter v{filesorter.VERSION}')
 def test_args(self):
    for a in [[],[str(self.r/'missing')],[str(script)],[str(self.r),'--yes','--dry-run'],[str(self.r),'--ye']]:
        self.unchanged(*a,folder=False,code=2)
 def test_empty(self):
    self.unchanged('--yes')
    self.unchanged('--undo','--yes')
 def test_skip(self):
    self.put('子目录/a.jpg')
    exe=self.r/script.name
    shutil.copyfile(script,exe)
    for package in ('core','platforms'):
        shutil.copytree(SRC/package,self.r/package,ignore=shutil.ignore_patterns('__pycache__'))
    self.unchanged('--yes',exe=exe)
    for package in ('core','platforms'):
        self.assertIn('共 0 个文件',self.unchanged(str(self.r/package),folder=False,exe=exe))
 def test_roundtrip(self):
    files={'甲.JpG':'图片','音 乐.MP3':'音频','a.mp4':'视频','b.tar.gz':'压缩包','报表.xlsx':'文档','未知.xyz':'其他','README':'其他'}
    env=self.put('.env',b'keep')
    for n in files:self.put(n,n.encode())
    a=self.unchanged()
    self.assertEqual(a,self.unchanged('--dry-run'))
    b=self.cli('--yes')
    self.assertNotIn('.env',a)
    self.assertEqual(env.read_bytes(),b'keep')
    self.assertEqual(a.splitlines()[1:-1],b.splitlines()[2:-1])
    for n,g in files.items():self.assertEqual((self.r/g/n).read_bytes(),n.encode())
    self.unchanged('--yes')
    self.unchanged('--undo')
    self.cli('--undo','--yes')
    for n in files:self.assertEqual((self.r/n).read_bytes(),n.encode())
    self.unchanged('--undo','--yes')
 def test_numbering(self):
    for n in ['图片/A.jpg','图片/a (1).jpg','a.jpg','a (2).jpg']:self.put(n,n.encode())
    self.cli('--yes')
    self.assertEqual((self.r/'图片/a (3).jpg').read_bytes(),b'a.jpg')
    self.cli('--undo','--yes')
    for n in ['图片/A.jpg','图片/a (1).jpg','a.jpg','a (2).jpg']:self.assertEqual((self.r/n).read_bytes(),n.encode())
 def test_category_block(self):
    self.put('图片');self.put('a.jpg')
    self.unchanged('--yes',code=2)
 def test_attributes(self):
    import ctypes,stat
    for n,flag in [('隐私.txt',stat.FILE_ATTRIBUTE_HIDDEN),('系统.jpg',stat.FILE_ATTRIBUTE_SYSTEM)]:
        p=self.put(n)
        self.assertTrue(ctypes.windll.kernel32.SetFileAttributesW(str(p),flag))
        self.assertTrue(p.stat().st_file_attributes & flag)
    self.assertIn('共 0',self.unchanged('--dry-run'))
    self.unchanged('--yes')
 def test_protected_tree(self):
    from unittest.mock import patch
    self.put('a.txt')
    with patch.dict(os.environ,{'ProgramData':str(self.r.parent)}):
        for flags in [[],['--yes'],['--undo','--yes']]:
            self.assertIn('受保护',self.unchanged(*flags,code=2))
    with patch.dict(os.environ,{'ProgramData':str(self.r.parent/'测试')}):
        self.assertIn('a.txt',self.unchanged())
 def test_protected_roots(self):
    import filesorter
    for path in [Path(self.r.anchor),Path.home(),Path(os.environ['SystemRoot']),Path(os.environ['SystemRoot'])/'System32']:
        with self.assertRaises(ValueError):
            filesorter.check_folder(path)
 def test_protected_after_sort(self):
    import ctypes,stat
    self.batch()
    self.assertTrue(ctypes.windll.kernel32.SetFileAttributesW(str(self.r/'图片/b.jpg'),stat.FILE_ATTRIBUTE_HIDDEN))
    self.assertIn('受保护',self.unchanged('--undo','--yes',code=2))
 def test_history_block(self):
    self.put('.filesorter');self.put('a.jpg')
    self.unchanged('--yes',code=2)
 def batch(self):
    self.put('a.pdf');self.put('b.jpg')
    self.cli('--yes')
 def test_conflict(self):
    self.batch();self.put('b.jpg',b'new');self.unchanged('--undo','--yes',code=2)
 def test_changed(self):
    self.batch();self.put('图片/b.jpg',b'changed');self.unchanged('--undo','--yes',code=2)
 def test_missing(self):
    self.batch();(self.r/'图片/b.jpg').rename(self.r/'other');self.unchanged('--undo','--yes',code=2)
 def test_replaced(self):
    self.batch();p=self.r/'图片/b.jpg';p.rename(self.r/'other');self.put('图片/b.jpg');self.unchanged('--undo','--yes',code=2)
 def test_log(self):
    self.batch();p=next((self.r/'.filesorter').glob('*.json'));data=json.loads(p.read_text(encoding='utf8'))
    for bad in ['{','{}','{"version":1,"files":[1]}']:
        p.write_text(bad);self.unchanged('--undo','--yes',code=2)
    data['files'][1][0]='../outside'
    p.write_text(json.dumps(data));self.unchanged('--undo','--yes',code=2)
 def test_latest(self):
    self.batch();self.put('c.zip');self.cli('--yes');self.cli('--undo','--yes')
    self.assertTrue((self.r/'c.zip').exists() and (self.r/'图片/b.jpg').exists())
    self.unchanged('--undo','--yes')
 def test_partial(self):
    a=self.put('a.pdf');b=self.put('b.jpg')
    with b.open('rb'):out=self.cli('--yes',code=1)
    for text in ['已移动 1',str(b),str(self.r/'图片/b.jpg'),'关闭相关文档','--undo --dry-run']:
        self.assertIn(text,out)
    self.cli('--undo','--yes');self.assertTrue(a.exists() and b.exists())
 def test_corrupt_log_guidance(self):
    self.batch()
    next((self.r/'.filesorter').glob('*.json')).write_bytes(b'{')
    out=self.unchanged('--undo','--yes',code=2)
    self.assertIn('请勿手改记录',out)
    self.assertIn('独立备份',out)
    self.assertNotIn('--yes',out)
 def test_partial_undo(self):
    self.batch()
    with (self.r/'图片/b.jpg').open('rb'):self.assertIn('已移动 1',self.cli('--undo','--yes',code=1))
    self.cli('--undo','--yes');self.assertTrue((self.r/'a.pdf').exists() and (self.r/'b.jpg').exists())
 def test_failed_batch_history(self):
    self.batch()
    with self.put('c.txt').open('rb'):self.assertIn('已移动 0',self.cli('--yes',code=1))
    print(self.cli('--undo','--yes'))
    self.assertTrue((self.r/'a.pdf').exists() and (self.r/'b.jpg').exists())
 def test_same_metadata(self):
    self.batch();p=self.r/'图片/b.jpg';s=p.stat();p.write_bytes(b'y');os.utime(p,ns=(s.st_atime_ns,s.st_mtime_ns))
    self.unchanged('--undo','--yes',code=2)
 def test_bulk(self):
    for i in range(120):self.put(str(i)+'.txt',bytes([i]))
    self.cli('--yes');self.cli('--undo','--yes')
    for i in range(120):self.assertEqual((self.r/(str(i)+'.txt')).read_bytes(),bytes([i]))

class Extra(Tests):
 def log(self):
    f=next((self.r/'.filesorter').glob('*.json'))
    return f,json.loads(f.read_text(encoding='utf8'))
 def test_record_size_limit(self):
    self.batch()
    f,_=self.log()
    with f.open('wb') as stream:
        stream.truncate(core.MAX_RECORD_BYTES+1)
    with patch.object(Path,'open',side_effect=AssertionError('oversized file opened')):
        with self.assertRaisesRegex(ValueError,'MiB'):
            core.read_record(f)
    self.assertIn('MiB',self.unchanged('--undo','--yes',code=2))
 def test_record_write_limits(self):
    f=self.r/'batch-1.pending'
    with self.assertRaisesRegex(ValueError,'分批'):
        core.save_plan(f,[None]*(core.MAX_RECORD_FILES+1),guard=None)
    with patch.object(history,'MAX_RECORD_BYTES',32):
        with self.assertRaisesRegex(ValueError,'MiB'):
            core.save_plan(f,[['a.txt','文档\\a.txt',[]]],guard=None)
    self.assertFalse(list(self.r.iterdir()))
 def test_record_strict_json(self):
    self.batch()
    f,d=self.log()
    for raw in (b'\xff',b'['*3000+b']'*3000,b'{"version":2,"version":2,"files":[]}',
                b'{"version":true,"files":[1]}',core.plan_bytes(dict(d,extra=1)),
                core.plan_bytes(dict(d,files=[0]*(core.MAX_RECORD_FILES+1)))):
        f.write_bytes(raw)
        with self.assertRaises(ValueError):
            core.review(self.r,True)
    self.assertTrue((self.r/'文档/a.pdf').exists())
 def test_record_paths_checked_before_file_access(self):
    self.batch()
    f,d=self.log()
    d={'version':2,'files':d['files']}
    for bad in ('图片\\..\\b.jpg','图片\\.\\b.jpg','图片//b.jpg','图片\\other.jpg',
                '图片\\b.jpg:stream','图片\\CON','文档\\b.jpg','C:\\图片\\b.jpg',
                '图片\\b (0).jpg','图片\\b.jpg.','图片\\b.jpg\0','图片\\\ud800'):
        d['files'][1][1]=bad
        f.write_text(json.dumps(d),encoding='utf8')
        with self.subTest(path=repr(bad)),patch.object(integrity,'fingerprint',side_effect=AssertionError):
            with self.assertRaises(ValueError):
                core.review(self.r,True)
 def test_record_invalid_identity(self):
    self.batch()
    f,d=self.log()
    for i,bad in ((0,True),(1,-1),(2,-1),(3,1.5),(4,'z'*64)):
        entries=json.loads(json.dumps(d['files']))
        entries[0][2][i]=bad
        f.write_bytes(core.plan_bytes({'version':2,'files':entries}))
        with self.assertRaisesRegex(ValueError,'标识'):
            core.review(self.r,True)
 def test_record_missing_entry(self):
    self.batch()
    f,d=self.log()
    d['files'].pop()
    f.write_bytes(core.plan_bytes(d))
    self.assertIn('完整性',self.unchanged('--undo','--yes',code=2))
 def test_record_changed_after_review(self):
    self.batch()
    f,d=self.log()
    _,_,batch=core.review(self.r,True)
    f.write_bytes(core.plan_bytes(d)+b' ')
    with self.assertRaisesRegex(ValueError,'重新预览'):
        core.begin_batch(batch,True,guard=None)
    self.assertTrue(f.exists())
 def test_damaged_latest_blocks_new_batch(self):
    self.batch()
    path,_=self.log()
    path.write_bytes(path.read_bytes()[:-1])
    self.put('新增.txt')
    self.unchanged('--undo','--yes',code=2)
    self.assertIn('请勿手改记录',self.unchanged('--yes',code=2))
 def test_sort_rechecks_previous_record_before_write(self):
    self.batch()
    path,_=self.log()
    _,_,batch=core.review(self.r,False)
    path.write_bytes(path.read_bytes()+b' ')
    with self.assertRaisesRegex(ValueError,'重新预览'):
        core.begin_batch(batch,False,guard=None)
 def test_sort_after_normal_edit(self):
    self.batch()
    self.put('图片/b.jpg',b'edited')
    self.put('新增.txt')
    self.cli('--yes')
    self.assertEqual((self.r/'文档/新增.txt').read_bytes(),b'x')
    self.assertEqual((self.r/'图片/b.jpg').read_bytes(),b'edited')
 def test_bad_checksum_blocks_sort_even_with_settled_record(self):
    self.batch()
    path,data=self.log()
    self.put('新增.txt')
    rows=list(core.preview(self.r))
    with core.directory_lock(self.r) as guard:
        guard.prepare(core.snapshot(self.r,rows))
        pending,_=core.record(self.r,rows,guard)
    data['checksum']='0'*64
    path.write_bytes(core.plan_bytes(data))
    for suffix in ('.pending','.restoring'):
        if pending.suffix!=suffix:
            pending=pending.rename(pending.with_suffix(suffix))
        self.assertIn('完整性',self.unchanged('--yes',code=2))
 def test_v2_undo_compatibility(self):
    self.batch()
    f,d=self.log()
    f.write_bytes(core.plan_bytes({'version':2,'files':d['files']}))
    self.assertIn('无法验证来源',self.unchanged('--undo'))
    self.assertIn('无法验证来源',self.cli('--undo','--yes'))
    self.assertEqual(f.read_bytes(),core.plan_bytes({'version':2,'files':d['files']}))
    self.assertEqual((self.r/'a.pdf').read_bytes(),b'x')
    self.assertEqual((self.r/'b.jpg').read_bytes(),b'x')
 def add_v4(self,source,number):
    from unittest.mock import Mock
    from core.auth_v4 import sign_new
    from core.history_v4 import Entry
    store=Mock()
    store.read.return_value=bytes(range(32))
    batch=f'batch-{number:020d}'
    entry=Entry((source.name,),('文档',source.name),core.FileIdentity(*core.fingerprint(source)))
    raw=sign_new(batch=batch,platform='windows',root=core.directory_id(self.r),files=(entry,),store=store)
    return self.put(f'.filesorter/{batch}.v4.json',raw)
 def test_newer_v4_blocks_legacy_writes_and_undo(self):
    self.batch()
    self.add_v4(self.put('新.txt'),10**20-1)
    for flags in [('--yes',),('--undo','--yes')]:
        self.assertIn('v4',self.unchanged(*flags,code=2))
 def test_older_v4_preserved_during_v3_undo(self):
    self.batch()
    v4=self.add_v4(self.put('备注.txt'),1)
    before=v4.read_bytes()
    self.cli('--undo','--yes')
    self.assertEqual(v4.read_bytes(),before)
    self.assertEqual((self.r/'a.pdf').read_bytes(),b'x')
 def test_settled_pending_cannot_bypass_newer_v4(self):
    source=self.put('样本.txt')
    rows=list(core.preview(self.r))
    with core.directory_lock(self.r) as guard:
        guard.prepare(core.snapshot(self.r,rows))
        pending,_=core.record(self.r,rows,guard)
    newer=self.put('另一份.txt')
    self.add_v4(newer,int(pending.stem.split('-')[1])+1)
    (self.r/'文档').mkdir()
    newer.rename(self.r/'文档'/newer.name)
    for suffix in ('.pending','.restoring'):
        if suffix != pending.suffix:
            pending=pending.rename(pending.with_suffix(suffix))
        for flags in [('--undo','--yes'),('--yes',)]:
            with self.subTest(suffix=suffix,flags=flags):
                self.assertIn('v4',self.unchanged(*flags,code=2))
    source.rename(self.r/'文档'/source.name)
    recovery,_,batch=core.review(self.r,True)
    self.assertEqual((len(recovery),batch.path),(1,pending))
 def make_legacy(self,f):
    d=json.loads(f.read_text(encoding='utf8'));d['version']=1;d.pop('checksum')
    for e in d['files']:e[2].pop()
    f.write_text(json.dumps(d))
 def test_legacy(self):
    self.batch()
    self.make_legacy(self.log()[0])
    for flags in [('--undo',),('--undo','--dry-run'),('--undo','--yes')]:
        result=self.unchanged(*flags,code=2)
        self.assertIn('旧版记录（v1）',result)
        self.assertIn('人工核查',result)
 def test_legacy_no_fallback(self):
    self.batch();self.put('c.zip');self.cli('--yes')
    self.make_legacy(max((self.r/'.filesorter').glob('*.json')))
    self.assertIn('旧版记录',self.unchanged('--undo','--yes',code=2))
 def test_legacy_interrupted_record(self):
    self.batch()
    f=self.log()[0];self.make_legacy(f)
    for suffix in ('.pending','.restoring'):
        f=f.rename(f.with_suffix(suffix))
        for flags in [('--yes',),('--undo','--yes')]:
            self.assertIn('旧版记录',self.unchanged(*flags,code=2))
 def test_missing_digest_cannot_claim_v2(self):
    self.batch()
    f,d=self.log();d.pop('checksum');d['version']=2
    d['files'][0][2].pop()
    f.write_text(json.dumps(d))
    self.assertIn('摘要无效',self.unchanged('--undo','--yes',code=2))
 def test_duplicate(self):
    self.batch()
    f,d=self.log();d['files'].append(d['files'][0])
    f.write_text(json.dumps(d));self.unchanged('--undo','--yes',code=2)
 def test_large(self):
    data=b'a'*(3*1024*1024)
    self.put('large.zip',data);self.cli('--yes')
    p=self.r/'压缩包/large.zip';s=p.stat()
    p.write_bytes(data[:-1]+b'b');os.utime(p,ns=(s.st_atime_ns,s.st_mtime_ns))
    self.unchanged('--undo','--yes',code=2)
 def test_unmoved(self):
    a=self.put('a.pdf');b=self.put('b.jpg')
    with b.open('rb'):self.assertIn('--undo --dry-run',self.cli('--yes',code=1))
    b.write_bytes(b'edited')
    self.cli('--undo','--yes')
    self.assertEqual(a.read_bytes(),b'x');self.assertEqual(b.read_bytes(),b'edited')
del Tests
unittest.main(verbosity=2)
