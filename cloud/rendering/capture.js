const args = __CLI__.args;
const project = await eda.dmt_Project.getCurrentProjectInfo();
if (!project || project.uuid !== args.projectId) throw new Error('Unexpected active project');
const tabId = await eda.dmt_EditorControl.openDocument(args.documentId);
if (!tabId) throw new Error('Document open failed');
if (!await eda.dmt_EditorControl.activateDocument(tabId)) throw new Error('Document activation failed');
if (!await eda.dmt_EditorControl.waitForDocumentReady(tabId, 60000)) throw new Error('Document not ready');
const current = await eda.dmt_SelectControl.getCurrentDocumentInfo();
const expectedType = args.kind === 'schematic' ? EDMT_EditorDocumentType.SCHEMATIC_PAGE : EDMT_EditorDocumentType.PCB;
if (!current || current.uuid !== args.documentId || current.documentType !== expectedType || current.parentProjectUuid !== args.projectId) throw new Error('Document identity or type mismatch');
if (args.kind === 'schematic') { const consistent = await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:60000}); if (!consistent.ok) throw new Error('Schematic not consistent: ' + JSON.stringify(consistent)); }
const bounds = await eda.dmt_EditorControl.zoomToAllPrimitives(tabId);
if (bounds === false) throw new Error('Fit-to-document failed');
if (!await eda.dmt_EditorControl.waitForDocumentReady(tabId, 60000)) throw new Error('Document lost readiness');
let image;
let exportInfo;
let method = 'eda.dmt_EditorControl.getCurrentRenderedAreaImage';
if (args.kind === 'schematic') {
 const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
 const page = pages.find(p => p.uuid === args.documentId);
 const schematics = await eda.dmt_Schematic.getAllSchematicsInfo();
 const schematic = schematics.find(s => s.uuid === page.parentSchematicUuid);
 if (!schematic) throw new Error('Schematic identity unavailable');
 image=await eda.sch_ManufactureData.getPngFile('schematic-'+schematic.uuid,{width:1600});
 method='eda.sch_ManufactureData.getPngFile';
 exportInfo={schematic_id:schematic.uuid,schematic_name:schematic.name,page_id:page.uuid,page_name:page.name,pages:pages.filter(p=>p.parentSchematicUuid===schematic.uuid).map(p=>({uuid:p.uuid,name:p.name}))};
} else { image=await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tabId); }
if (!image || !image.size || !['image/png','application/zip'].includes(image.type)) throw new Error('No PNG from official canvas');
const saved = await eda.sys_FileSystem.saveFileToFileSystem(args.output, image);
if (!saved) throw new Error('Image save failed');
return {saved, exportInfo, exportName: image.name, output: args.output, bytes: image.size, mime: image.type, editorVersion: eda.sys_Environment.getEditorCurrentVersion(), document: current, bounds, tabId, method, view: 'zoomToAllPrimitives', layers: args.kind === 'pcb' ? await eda.pcb_Layer.getAllLayers() : undefined};
