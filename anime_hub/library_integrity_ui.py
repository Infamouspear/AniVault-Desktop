"""An explicit, local repair preview inside Scanner Review."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QListWidget,QListWidgetItem,QTextEdit,QComboBox
from shiboken6 import isValid


class LibraryRepair(QDialog):
    def __init__(self,window,scope='normal'):
        super().__init__(window);self.window=window;self.scope=scope;self.plan=None;self.busy=False;self.choices={}
        self.setWindowTitle('Library Health · Repair preview');self.resize(1000,700);self.setAttribute(Qt.WA_DeleteOnClose)
        layout=QVBoxLayout(self);title=QLabel('Library Health · Repair preview');title.setObjectName('title');layout.addWidget(title)
        note=QLabel('Preview local evidence before applying changes. Safe corrections hide supporting-asset cards or attach unmistakable bonus files. Shows, original files and history are retained. Ambiguous releases remain for review.');note.setWordWrap(True);layout.addWidget(note)
        self.summary=QLabel('');self.summary.setWordWrap(True);layout.addWidget(self.summary)
        self.filter=QComboBox();self.filter.addItems(['Safe corrections and needs review','All entries']);self.filter.currentIndexChanged.connect(self.render);layout.addWidget(self.filter)
        body=QHBoxLayout();self.entries=QListWidget();self.entries.setMinimumWidth(330);body.addWidget(self.entries);self.details=QTextEdit();self.details.setReadOnly(True);body.addWidget(self.details,2);layout.addLayout(body)
        ownership=QHBoxLayout();ownership.addWidget(QLabel('Reviewed extras owner:'));self.owner=QComboBox();ownership.addWidget(self.owner,1);choose=QPushButton('Attach to this owner');choose.clicked.connect(self.choose_owner);ownership.addWidget(choose);layout.addLayout(ownership)
        controls=QHBoxLayout();refresh=QPushButton('Refresh preview');refresh.clicked.connect(self.refresh);controls.addWidget(refresh);self.save=QPushButton('Apply checked corrections');self.save.setObjectName('primary');self.save.clicked.connect(self.apply);controls.addWidget(self.save);close=QPushButton('Close');close.clicked.connect(self.close);controls.addWidget(close);layout.addLayout(controls)
        self.entries.currentItemChanged.connect(self.select);self.refresh()

    def allowed(self):
        return isValid(self) and not self.window._closing and self.window._organization_allowed(self.scope)

    def work(self,name,operation,done):
        if self.busy or not self.allowed():return
        self.busy=True;self.save.setEnabled(False)
        def success(value):
            if not self.allowed():return
            self.busy=False;self.save.setEnabled(True);done(value)
        def failure(exc):
            if not self.allowed():return
            self.busy=False;self.save.setEnabled(True);self.summary.setText('No repairs applied. '+str(exc))
        self.window._submit_discover_job('library-repair:'+str(id(self))+name,operation,success,failure,priority=True)

    def refresh(self):
        from .database import Database
        from .library_integrity import preview
        path=self.window.db.path;scope=self.scope
        def operation():
            db=Database(path)
            try:return preview(db,scope)
            finally:db.connection.close()
        def done(plan):
            self.plan=plan;self.choices={};self.render();c=plan['counts'];self.summary.setText(f"{c['safe']} safe corrections · {c['review']} need review · {c['unchanged']} unchanged. Check each correction you want to apply. A database backup is created first.")
        self.summary.setText('Reading local source evidence…');self.work('preview',operation,done)

    def render(self,*_):
        self.entries.clear()
        if not self.plan:return
        for entry in self.plan['entries']:
            if not self.filter.currentIndex() and entry['category']=='unchanged' and not entry.get('duplicate_review') and not entry.get('metadata_review'):continue
            label='Metadata review' if entry['category']=='unchanged' and entry.get('metadata_review') else entry['category'].title()
            item=QListWidgetItem(entry['title']+'\n'+label+(' · duplicate review' if entry.get('duplicate_review') else ''));item.setData(Qt.UserRole,entry)
            if entry['category']=='safe':item.setFlags(item.flags()|Qt.ItemIsUserCheckable);item.setCheckState(Qt.Unchecked)
            self.entries.addItem(item)
        if self.entries.count():self.entries.setCurrentRow(0)

    def select(self,current,*_):
        self.owner.clear()
        if current is None:return
        e=current.data(Qt.UserRole)
        action={'none':'Keep this entry for review','retire_nonmedia':'Hide supporting-assets card; retain its files and history','attach_extras':'Attach bonus media to its identified local owner'}.get(e['action'],'Keep this entry for review')
        self.details.setPlainText('\n'.join([e['title'],f"Local ID: {e['source_id']}",e['path'],e['reason'],e.get('duplicate_review',''),f"Artwork: {e.get('artwork','Not checked')}",('Metadata association needs review; no automatic replacement.' if e.get('metadata_review') else ''),'Franchise: '+str(e.get('franchise') or 'Independent entry'),*e.get('grouping_reason',[]),f"Proposed action: {action}",'Changes do not delete source rows or original files.']))
        for aid in e.get('owner_candidates',[]):
            row=self.window.db.anime(aid)
            if row:self.owner.addItem(f"{row['title']} · Local {aid} · {row['root_path']}",aid)

    def choose_owner(self):
        current=self.entries.currentItem()
        if not current or self.owner.currentIndex()<0:return
        e=current.data(Qt.UserRole)
        if e.get('manual_protected'):return
        self.choices[e['source_id']]=self.owner.currentData();current.setFlags(current.flags()|Qt.ItemIsUserCheckable);current.setCheckState(Qt.Checked)
        self.summary.setText(f"Reviewed attachment selected for local {e['source_id']}. Apply checked corrections to save it; no files will be moved.")

    def apply(self):
        if not self.plan or self.busy:return
        # Do not race filesystem indexing or metadata writes with an approved plan.
        if any(worker is not None and worker.isRunning() for worker in (self.window.scan_worker,self.window.metadata_worker)):
            self.summary.setText('Pause metadata and wait for the current scan/job to finish, then refresh this preview.');return
        ids=[self.entries.item(i).data(Qt.UserRole)['source_id'] for i in range(self.entries.count()) if self.entries.item(i).checkState()==Qt.Checked]
        if not ids:self.summary.setText('Check the corrections you want to apply first.');return
        from .database import Database
        from .library_integrity import apply
        path=self.window.db.path;plan=self.plan;choices=dict(self.choices)
        def operation():
            db=Database(path)
            try:return apply(db,plan,ids,choices)
            finally:db.connection.close()
        def done(backup):
            self.window._library_cache_dirty=True;self.window._library_page_cache.clear();self.window._library_franchise_cache={}
            self.plan=None;self.entries.clear();self.details.clear();self.summary.setText('Corrections applied. Backup: '+str(backup)+'. Reopen the library to see the repaired cards and Extras. Rescans retain approved ownership.')
        self.work('apply',operation,done)
