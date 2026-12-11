"""Edition controls within the existing desktop detail and library interfaces."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,
    QListWidget,QComboBox,QCheckBox,QFileDialog,QTableWidget,QTableWidgetItem,QHeaderView,QFrame)
from shiboken6 import isValid
from .editions import technical_tags
from .organization import metadata,display_title


def size_text(value):
    if value is None:return 'Size unknown'
    value=float(value)
    for unit in ('B','KiB','MiB','GiB','TiB'):
        if value<1024 or unit=='TiB':return f'{value:.1f} {unit}'
        value/=1024


def files_size_text(files):
    from .editions import Editions
    files=Editions.unique_files(files);known=[r['size_bytes'] for r in files if r['size_bytes'] is not None]
    if not files or not known:return 'Size unknown'
    return size_text(sum(known))+(' known; some sizes unknown' if len(known)<len(files) else '')


def group_size_text(row):
    if not row.get('edition_storage_known'):return 'Size unknown'
    return size_text(row['edition_storage_bytes'])+('+' if row['edition_storage_known']<row['edition_storage_files'] else '')


def summary(window,anime_id):
    row=window.db.anime(anime_id)
    if not row:return ''
    return f"{row.get('edition_count',1)} editions · {group_size_text(row)} indexed"


def editions_section(window,layout,anime_id,edition_id):
    frame=QFrame();frame.setObjectName('editionsPanel');body=QVBoxLayout(frame)
    title=QLabel('Editions');title.setObjectName('section');body.addWidget(title)
    group=window.db.editions.group(anime_id)
    row=QHBoxLayout()
    if group:
        members=window.db.editions.members(anime_id)
        combo=QComboBox();combo.setObjectName('editionSelector')
        for member in members:combo.addItem(member['edition_name'],member['id'])
        combo.setCurrentIndex(max(0,combo.findData(edition_id)));row.addWidget(combo,1)
        def select():
            window.db.editions.set_choice(anime_id,combo.currentData())
            window._library_cache_dirty=True;window.show_detail(anime_id)
        combo.currentIndexChanged.connect(select)
        default=QPushButton('Set as default');default.setObjectName('editionSetDefault')
        def set_default():
            window.db.editions.set_choice(anime_id,edition_id,default=True)
            window._library_cache_dirty=True;window.show_detail(anime_id)
        default.clicked.connect(set_default);row.addWidget(default)
        body.addWidget(QLabel(summary(window,anime_id)))
        selected=next((r for r in members if r['id']==edition_id),None)
        if selected:
            files=window.db.editions.files(anime_id,edition_id)
            regular=[r for r in files if r['kind']=='episode']
            extras=[r for r in files if r['kind']!='episode']
            tags=technical_tags(selected['edition_name']+' '+Path(selected['root_path']).name+' '+' '.join(Path(r['path']).name for r in regular[:8]))
            hint=QLabel('Filename / custom-label tags: '+(' · '.join(dict.fromkeys(tags.values())) or 'No technical tags identified'))
            hint.setObjectName('muted');hint.setWordWrap(True);body.addWidget(hint)
            mapped={r[0] for r in window.db.connection.execute('SELECT DISTINCT media_id FROM edition_episode_links WHERE group_id=?',(group['id'],))}
            unlinked=sum(r['id'] not in mapped for r in regular)
            text=f"{len(regular)} regular files · {len(extras)} extras · {files_size_text(files)}"
            if unlinked:text+=f' · {unlinked} files need episode mapping review; their completion is independent'
            if not window.db.editions.available(selected):text+=' · Source unavailable; default playback uses an available edition'
            label=QLabel(text);label.setWordWrap(True);body.addWidget(label)
        mapping=QPushButton('Review episode mappings');mapping.setObjectName('editionMappings')
        def review():
            if MappingDialog(window,anime_id,edition_id).exec()==QDialog.Accepted:window.show_detail(anime_id)
        mapping.clicked.connect(review);row.addWidget(mapping)
    else:
        label=QLabel('Current release · add or link another edition without changing its files.');label.setWordWrap(True);row.addWidget(label,1)
    manage=QPushButton('Manage editions');manage.setObjectName('manageEditions')
    def open_manage():
        dialog=EditionDialog(window,anime_id);dialog.exec()
        if not window._closing and not dialog.played:
            window._library_cache_dirty=True;window.show_detail(dialog.anime_id)
    manage.clicked.connect(open_manage);row.addWidget(manage);body.addLayout(row);layout.addWidget(frame)


class MappingDialog(QDialog):
    def __init__(self,window,anime_id,edition_id):
        super().__init__(window);self.window=window;self.anime_id=anime_id;self.edition_id=edition_id
        self.setWindowTitle('Review edition episode mappings');self.resize(980,600)
        outer=QVBoxLayout(self)
        hint=QLabel('Confirm equivalent content, not just matching numbers. Enter logical episode labels separated by commas for combined files. Several files may map to one logical episode; all its pieces must complete. Leave a field blank to keep that file independent. Resume timestamps are never copied.');hint.setWordWrap(True);outer.addWidget(hint)
        self.message=QLabel();self.message.setWordWrap(True);outer.addWidget(self.message)
        self.table=QTableWidget();self.table.setObjectName('editionMappingTable');self.table.setColumnCount(2);self.table.setHorizontalHeaderLabels(['Physical file','Equivalent logical episodes']);outer.addWidget(self.table,1)
        row=QHBoxLayout();add=QPushButton('Add logical episode');add.clicked.connect(self.add_episode);row.addWidget(add);row.addStretch();save=QPushButton('Save mappings');save.clicked.connect(self.save);row.addWidget(save);close=QPushButton('Close');close.clicked.connect(self.reject);row.addWidget(close);outer.addLayout(row);self.refresh()

    def refresh(self):
        store=self.window.db.editions;group=store.group(self.anime_id)
        if not group:self.reject();return
        eps=store.snapshot()['episodes'][group['id']]
        counts={e['label']:sum(x['label']==e['label'] for x in eps.values()) for e in eps.values()}
        self.labels={e['label'] if counts[e['label']]==1 else key:key for key,e in eps.items()}
        reverse={key:label for label,key in self.labels.items()}
        files=[r for r in self.window.db.media(self.edition_id) if r['kind']=='episode']
        self.table.setRowCount(len(files))
        for i,file in enumerate(files):
            name=QTableWidgetItem(Path(file['path']).name);name.setFlags(name.flags() & ~Qt.ItemIsEditable);name.setData(Qt.UserRole,file['id']);self.table.setItem(i,0,name)
            links=store.snapshot()['links'].get(file['id'],[])
            self.table.setItem(i,1,QTableWidgetItem(', '.join(reverse[l['episode_key']] for l in links)))
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch);self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.Stretch)
        self.message.setText('Logical episodes: '+', '.join(self.labels))

    def add_episode(self):
        from .app import AniVaultDialog
        label=AniVaultDialog.text(self,'Logical episode','Label for the logical episode:')
        if label is None:return
        try:self.window.db.editions.add_episode(self.anime_id,label);self.refresh()
        except ValueError as error:self.message.setText(str(error))

    def save(self):
        prepared=[]
        try:
            for i in range(self.table.rowCount()):
                values=[v.strip() for v in self.table.item(i,1).text().split(',') if v.strip()]
                if any(v not in self.labels for v in values):raise ValueError('Use the logical episode labels listed above.')
                prepared.append((self.table.item(i,0).data(Qt.UserRole),[self.labels[v] for v in values]))
            for media_id,keys in prepared:self.window.db.editions.mapping(media_id,keys)
            self.window._library_cache_dirty=True;self.accept()
        except ValueError as error:self.message.setText(str(error))


class EditionDialog(QDialog):
    def __init__(self,window,anime_id):
        super().__init__(window);self.window=window;self.anime_id=window.db.editions.logical_id(anime_id);self.played=False
        self.scope=window.db.anime_scope(self.anime_id);self.setWindowTitle('Manage editions');self.resize(1000,620)
        outer=QVBoxLayout(self);title=QLabel('Editions');title.setObjectName('title');outer.addWidget(title)
        hint=QLabel('Edition labels and associations affect AniVault only. Source files are never renamed, moved, converted or deleted. Original release preferences are retained for ungrouping.');hint.setWordWrap(True);outer.addWidget(hint)
        self.message=QLabel();self.message.setWordWrap(True);outer.addWidget(self.message)
        self.list=QListWidget();self.list.setObjectName('editionList');outer.addWidget(self.list,1)
        row=QHBoxLayout()
        for text,fn in [('Play',self.play),('View files',self.view_files),('Open source folder',self.folder),('Rename edition',self.rename),('Set default',self.default),('Episode mappings',self.map_episodes)]:
            button=QPushButton(text);button.clicked.connect(fn);row.addWidget(button)
        outer.addLayout(row);row=QHBoxLayout()
        for text,fn in [('Link existing release',self.link),('New edition from folder',self.add_folder),('Ungroup selected',self.detach),('Remove / restore edition',self.remove)]:
            button=QPushButton(text);button.clicked.connect(fn);row.addWidget(button)
        outer.addLayout(row);close=QPushButton('Close');close.clicked.connect(self.accept);outer.addWidget(close,0,Qt.AlignRight);self.refresh()

    def refresh(self):
        store=self.window.db.editions;group=store.group(self.anime_id)
        self.rows=store.members(self.anime_id,True) if group else [dict(self.window.db.anime(self.anime_id))] if self.window.db.anime(self.anime_id) else []
        self.list.clear()
        for row in self.rows:
            files=self.window.db.media(row['id']);regular=[m for m in files if m['kind']=='episode' and m['present']];extras=[m for m in files if m['kind'] not in ('episode','ignore') and m['present']]
            name=row.get('edition_name') or Path(row['root_path']).name
            status='Removed from AniVault' if row.get('removed') else row.get('availability') or 'Indexed'
            default=' · Default preference' if group and group['default_id']==row['id'] else ''
            tags=technical_tags(name+' '+Path(row['root_path']).name+' '+' '.join(Path(m['path']).name for m in regular[:8]))
            self.list.addItem(f"{name}{default}\n{len(regular)} regular files · {len(extras)} extras · {files_size_text([m for m in files if m['present'] and m['kind']!='ignore'])} · {status}\nFilename / custom-label tags: {' · '.join(tags.values()) or 'Unknown'}")
        if self.rows:self.list.setCurrentRow(0)

    def selected(self):
        i=self.list.currentRow();return self.rows[i] if 0<=i<len(self.rows) else None

    def act(self,operation):
        if self.window._closing or not self.window._organization_allowed(self.scope):return
        try:
            operation();self.window._library_cache_dirty=True;self.refresh()
        except (ValueError,OSError) as error:self.message.setText(str(error))

    def play(self):
        row=self.selected()
        if not row or row.get('removed'):return
        episode=self.window.db.next_unwatched(self.anime_id,row['id'])
        if episode:self.played=True;self.accept();self.window.play(episode['path'],episode['id'],self.anime_id)
        else:self.message.setText('No unwatched playable file in this edition. Use View files to inspect it.')

    def view_files(self):
        row=self.selected()
        if not row:return
        dialog=QDialog(self);dialog.setWindowTitle('Edition files');dialog.resize(1100,650);outer=QVBoxLayout(dialog)
        label=QLabel(row['root_path']);label.setTextFormat(Qt.PlainText);label.setWordWrap(True);outer.addWidget(label)
        table=QTableWidget();table.setObjectName('editionFilesTable');table.setColumnCount(5);table.setHorizontalHeaderLabels(['File','Role','Episode label','Resume in this file','Indexed size'])
        files=self.window.db.media(row['id']);table.setRowCount(len(files))
        for i,file in enumerate(files):
            values=(Path(file['path']).name,file['kind'],file['episode_label'] or file['episode'] or '—',f"{file['resume_position_ms']/1000:.1f} s",size_text(file['size_bytes']))
            for j,value in enumerate(values):item=QTableWidgetItem(str(value));item.setFlags(item.flags() & ~Qt.ItemIsEditable);table.setItem(i,j,item)
        table.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch);outer.addWidget(table);close=QPushButton('Close');close.clicked.connect(dialog.accept);outer.addWidget(close);dialog.exec()

    def folder(self):
        row=self.selected()
        if row:self.window.open_folder(row['root_path'])

    def rename(self):
        from .app import AniVaultDialog
        row=self.selected()
        if not row:return
        if not self.window.db.editions.group(self.anime_id):self.message.setText('Link another release first to create editions.');return
        value=AniVaultDialog.text(self,'Edition label','Display name:',row['edition_name'])
        if value is not None:self.act(lambda:self.window.db.editions.rename(row['id'],value))

    def default(self):
        row=self.selected()
        if row and self.window.db.editions.group(self.anime_id):self.act(lambda:self.window.db.editions.set_choice(self.anime_id,row['id'],default=True))

    def map_episodes(self):
        row=self.selected()
        if row and self.window.db.editions.group(self.anime_id):MappingDialog(self.window,self.anime_id,row['id']).exec();self.refresh()

    def _attach(self,release_id,equivalent):
        store=self.window.db.editions
        if store.same(self.anime_id,release_id):self.anime_id=store.logical_id(release_id);return
        self.anime_id=store.move(release_id,self.anime_id,equivalent) if store.group(release_id) else store.link(self.anime_id,release_id,equivalent=equivalent)

    def link(self):
        dialog=QDialog(self);dialog.setWindowTitle('Link a release as an edition');outer=QVBoxLayout(dialog)
        hint=QLabel('Choose another physical release of this same anime. Seasons, sequels, movies and unrelated specials should remain separate.');hint.setWordWrap(True);outer.addWidget(hint)
        choices=QComboBox();choices.setObjectName('editionLinkChoice')
        for row in self.window.db.anime_list(include_retired=True):
            if self.window.db.anime_scope(row,fresh=False)!=self.scope or self.window.db.editions.same(self.anime_id,row['id']) or row['id']==self.anime_id:continue
            choices.addItem(display_title(metadata(row['metadata_json']))+' — '+Path(row['root_path']).name,row['id'])
        outer.addWidget(choices);equivalent=QCheckBox('I confirm the regular episode sequences represent the same content in the same order.');equivalent.setObjectName('editionEquivalent');outer.addWidget(equivalent)
        help=QLabel('Unchecked or incompatible sequences remain independently tracked until you review their episode mappings. File resume positions remain independent.');help.setWordWrap(True);outer.addWidget(help)
        button=QPushButton('Link edition');button.clicked.connect(dialog.accept);button.setEnabled(choices.count()>0);outer.addWidget(button)
        if dialog.exec()==QDialog.Accepted:self.act(lambda:self._attach(choices.currentData(),equivalent.isChecked()))

    def add_folder(self):
        folder=QFileDialog.getExistingDirectory(self,'Choose the physical release folder')
        if not folder:return
        self.message.setText('Indexing this release locally; no AniList requests are needed…')
        path=Path(folder);scope=self.scope
        def operation():
            from .database import Database
            from .scanner import scan_release
            db=Database(self.window.db_path)
            try:
                scan_release(path,db)
                if not db.last_scan_completed:raise ValueError('Release indexing did not complete; existing records were retained.')
                return next((r['id'] for r in db.anime_list() if Path(r['root_path'])==path),None)
            finally:db.connection.close()
        def loaded(identifier):
            if not isValid(self) or self.window._closing or not self.window._organization_allowed(scope):return
            if identifier:self.act(lambda:self._attach(identifier,False));self.message.setText('Edition indexed. Review episode mappings before sharing completion.')
        def failed(error):
            if isValid(self):self.message.setText('Unable to index this folder. Existing associations were retained.')
        self.window._submit_discover_job('edition-index',operation,loaded,failed)

    def detach(self):
        from .app import AniVaultDialog
        row=self.selected()
        if not row:return
        if not self.window.db.editions.group(self.anime_id):
            if self.window.db.editions.snapshot()['members'].get(row['id']):self.act(lambda:self.window.db.editions.detach(row['id']))
            return
        choice=AniVaultDialog.choose(self,'Ungroup edition','Keep current shared preferences and mapped completion, or restore original per-release preferences? Original records and file resumes remain intact.',(('Keep shared state','shared'),('Restore original preferences','original'),('Cancel',None)))
        if choice is None:return
        def perform():self.window.db.editions.detach(row['id'],choice=='original');self.anime_id=row['id']
        self.act(perform)

    def remove(self):
        from .app import AniVaultDialog
        row=self.selected()
        if not row or not self.window.db.editions.group(self.anime_id):return
        restore=bool(row.get('removed'))
        if restore or AniVaultDialog.confirm(self,'Remove edition from AniVault','Only this edition will be hidden. Its files, progress and association are retained for restoration.','Remove edition'):
            self.act(lambda:self.window.db.editions.remove(row['id'],not restore))


def manage_library_editions(window,scope='normal'):
    if not window._organization_allowed(scope):return
    dialog=QDialog(window);dialog.setWindowTitle('Manage library editions');outer=QVBoxLayout(dialog)
    outer.addWidget(QLabel('Choose an anime or an existing edition group, including removed editions.'))
    choices=QComboBox();choices.setMinimumWidth(500)
    for gid in window.db.editions.snapshot()['groups']:
        row=window.db.editions.logical_row(-gid)
        if row and window.db.anime_scope(row,fresh=False)==scope:choices.addItem(display_title(metadata(row['metadata_json']))+' — edition group',-gid)
    for row in window.db.anime_list(include_retired=True):
        if window.db.anime_scope(row,fresh=False)!=scope or window.db.editions.group(row['id']):continue
        choices.addItem(display_title(metadata(row['metadata_json']))+' — '+Path(row['root_path']).name,row['id'])
    outer.addWidget(choices);button=QPushButton('Manage editions');button.setEnabled(choices.count()>0);button.clicked.connect(dialog.accept);outer.addWidget(button)
    if dialog.exec()==QDialog.Accepted:
        edition=EditionDialog(window,choices.currentData());edition.exec();window._library_cache_dirty=True
        if not edition.played and not window._closing:window.show_library(scope=scope)
