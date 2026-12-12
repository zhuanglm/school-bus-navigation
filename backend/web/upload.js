'use strict';
// Mobile upload → parse result → compare with saved versions (docs/UI-DESIGN.md, part 2 §2 and part 3 §1).
// Uses the same endpoints as the desktop preview (app.js): /api/uploads, /api/jobs/:id, .../runs/:i/compare and /save.
// Before authorisation the server sends student counts only; nothing here asks for or shows student names.
// Every PDF-origin string is inserted with textContent, never as HTML.
const words={
zh:{title:'上传路书',step_org:'运输局 · 公司',step_vehicle:'选择车型',step_file:'选择路书 PDF',authority:'运输局',operator:'公司 / 承运商',
 vehicle:'车身类型',wheelchair:'轮椅配置',wc_no:'无',wc_yes:'有',wc_unknown:'未知',MINIVAN_short:'Mini van',MINIBUS_short:'Minibus',BIG_YELLOW_short:'Big Yellow',UNKNOWN_short:'未知',
 MINIVAN:'Mini van',MINIBUS:'Minibus',BIG_YELLOW:'Big Yellow',UNKNOWN:'未知车型',
 vehicle_hint:'作为这份 PDF 里每个 Run 的默认车型，解析后可逐个修改。',choose:'选择 PDF',file_hint:'PDF 路书 · 自动拆成单独的 Run',no_file:'还没有选择文件',state_ready:'就绪',state_parsing:'解析中',state_error:'出错',state_rejected:'被拒绝',progress_leave:'返回线路列表',parsing_file:f=>`正在解析 ${f}`,b_upload:'上传中',b_queued:'排队中',b_parsing:'读取路书',b_mapping:'地图匹配',s_uploaded:'PDF 已上传',s_uploading:'正在上传 PDF…',s_queued:'排队等待处理…',s_parsing:'正在读取路书、拆分 Run…',s_split:(n,c)=>`已拆分 ${n} 个 Run（${c}）`,s_mapping:'正在核对站点坐标和道路…',flash_saved:r=>`${r} 已保存为草稿`,limits:'Voyago 或 BusPlanner 导出的文字版 PDF，不超过 5 MB、15 页',
 warning:'PDF 处理后删除，不长期保存。解析结果约 30 分钟内有效，只有按 Run 保存后才存入服务器。',parse:'上传并解析 Run',context_retry:'重新加载',
 nav_routes:'线路',nav_upload:'上传',nav_account:'我的',desktop:'电脑版详细预览',back:'返回',
 progress_hint:'解析将在后台继续。本次结果尚未保存，约 30 分钟内可返回查看；服务器重启后需重新上传。',parsing_title:'正在解析',stage_upload:'上传文件',stage_queued:'排队等待处理',stage_parsing:'读取路书并匹配地图（可能需要一分钟）',
 retry:'重试',choose_other:'选择其他 PDF',new_upload:'上传另一份 PDF',kept_vehicle:v=>`已保留你的车型选择（${v}），可直接重试。`,
 fail_title:'无法解析这份 PDF',reject_title:'上传被拒绝',wait_title:'暂时无法处理',
 result_title:(route,n)=>`${route?`线路 ${route} · `:''}拆出 ${n} 个 Run`,generated:d=>`PDF 生成于 ${d}`,
 m_runs:'Run',m_stops:'站点',m_riders:'学生',
 unsaved:n=>n?`还有 ${n} 个 Run 尚未保存。保存前只是临时预览，约 30 分钟后或服务器重启后失效。`:'这份 PDF 的 Run 都已处理。',
 route_missing:'PDF 中没有识别出线路号。请填写（例如 V06），保存时使用；这个 PDF 的所有 Run 共用。',route_label:'线路号',route_ok:'确定',route_set:r=>`线路号：${r}（手动填写）`,route_change:'修改',st_needs_route:'请先填写线路号',route_first:'先在上方填写线路号，再比对和保存。',route_required:'请先填写线路号。',invalid_route:'线路号只能包含字母、数字、点和横线。',operator_unrecognized:'PDF 中未识别到运营方，需要管理员确认归属。',map_failed:'地图候选生成失败，解析结果仍可核对和保存。',
 st_checking:'正在比对已有线路…',st_new:'新线路 · 未保存',st_same:'已有线路 · 内容相同',st_changed:'已有线路 · 有变化',st_saved:'已保存草稿',st_frozen:'已批准 · 内容相同',st_kept:'已保留原有',st_failed:'解析失败',st_error:'比对失败',
 stops_n:n=>`${n} 站`,riders_n:n=>`${n} 名学生`,met:(jk,sk,o)=>`需接车 JK ${jk} · SK ${sk}${o?` · 其他 ${o}`:''}`,located:(a,b)=>`地图已定位 ${a}/${b} 站`,checks_ok:'路书数字核对通过',checks_bad:n=>`路书核对有 ${n} 项提示`,
 stop_list:n=>`查看站点（${n}）`,run_vehicle:'本 Run 车型',vehicle_unsaved:'仅在本次预览中修改，保存时生效。',
 save_new:'保存为草稿',save_hint:'保存只建立草稿，之后在地图上确认站点；不会批准路线。',saving:'正在保存…',
 saved_CREATED:'已保存为草稿。',saved_RESTORED:'你之前已保存过相同内容的草稿，已直接打开它（没有重复建立）。',saved_REUSED_FROZEN:'已有内容相同的已批准版本，没有新建草稿，也没有改动它。',
 open_saved:'打开路线，确认站点',open_approved:'打开已批准的路线',kept:'已保留原有版本，本次上传没有生效。',
 retry_compare:'重新比对',compare_failed:'比对失败，请重试。',run_parse_failed:'这个 Run 解析失败，不能保存。可以检查 PDF 后重新上传。',
 save_failed:'保存失败，可直接重试；重试不会产生重复草稿。',
 leave_title:'还有 Run 没有保存',leave_text:n=>`有 ${n} 个 Run 还没保存。离开后 30 分钟内从“上传”回到本页仍可继续（仅限这个浏览器窗口）；之后或服务器重启后需要重新上传。`,leave_stay:'留下继续处理',leave_go:'仍然离开',
 context_loading:'正在加载运输局和公司…',context_failed:'无法加载运输局和公司，请重试。',
 file_required:'请先选择 PDF 文件。',file_read_failed:'无法读取所选文件。请重新选择 Google Drive 中的 PDF；仍失败时，先下载到手机，再从“下载”目录选择。',pdf_required:'请选择 PDF 文件。',file_too_large:'文件超过 5 MB 上限。',organization_required:'请选择运输局和公司。',vehicle_body_group_required:'请选择车型（不确定时选“未知”）。',invalid_wheelchair:'轮椅配置无效。',
 synthetic_only:'当前服务器只接受测试样本，不接受真实路书。',queue_full:'当前任务较多，请稍后重试。',operator_mismatch:'承运商不符：这份路书属于其他公司，没有导入任何 Run。',
 page_limit:'PDF 超过 15 页或没有页面。',text_pdf_required:'需要文字版 PDF，暂不支持扫描件或图片。',text_limit:'PDF 文字量超过上限。',
 unsupported_format:'格式不支持：目前支持 Voyago 和 BusPlanner 路书。其他格式需要管理员先添加解析配置。',format_conflict:'格式冲突：有两份解析配置都认为能读这个文件，请联系管理员。',
 no_runs:'没有识别到任何 Run。',parse_failed:'解析失败，请检查文件后重试。',parse_timeout:'处理超时，请稍后重试。',expired:'上次的解析结果已过期（约 30 分钟），请重新上传。',
 storage_disabled:'服务器尚未启用保存功能。',baseline_gone:'比较对象已不存在，请重新保存，系统会再次比较。',baseline_version_required:'请先查看差异再选择。',school_year_not_configured:'服务器还没有设置当前学年，请联系管理员。',
 error:'处理失败，请检查文件或重试。'},
en:{title:'Upload route book',step_org:'Authority · company',step_vehicle:'Select vehicle type',step_file:'Choose route sheet PDF',authority:'Transportation authority',operator:'Company / operator',
 vehicle:'Body type',wheelchair:'Wheelchair',wc_no:'No',wc_yes:'Yes',wc_unknown:'Unknown',MINIVAN_short:'Mini van',MINIBUS_short:'Minibus',BIG_YELLOW_short:'Big Yellow',UNKNOWN_short:'Unknown',
 MINIVAN:'Mini van',MINIBUS:'Minibus',BIG_YELLOW:'Big Yellow',UNKNOWN:'Unknown vehicle',
 vehicle_hint:'Default for every run in this PDF; each run can be changed after parsing.',choose:'Choose PDF',file_hint:'PDF route sheet · Splits into individual Runs automatically',no_file:'No file chosen yet',state_ready:'Ready',state_parsing:'Parsing',state_error:'Error',state_rejected:'Rejected',progress_leave:'Back to route list',parsing_file:f=>`Parsing ${f}`,b_upload:'Uploading',b_queued:'Queued',b_parsing:'Reading',b_mapping:'Map matching',s_uploaded:'PDF uploaded',s_uploading:'Uploading PDF…',s_queued:'Waiting in queue…',s_parsing:'Reading the route sheet and splitting Runs…',s_split:(n,c)=>`Split ${n} Run${n===1?'':'s'} (${c})`,s_mapping:'Checking stop coordinates & street geometry…',flash_saved:r=>`${r} saved as a draft`,limits:'Text-based Voyago or BusPlanner PDF, up to 5 MB and 15 pages',
 warning:'The PDF is deleted after processing. Results stay available for about 30 minutes; only runs you save are stored on the server.',parse:'Upload & Parse Runs',context_retry:'Reload',
 nav_routes:'Routes',nav_upload:'Upload',nav_account:'Account',desktop:'Detailed desktop preview',back:'Back',
 progress_hint:'Parsing continues in the background. This result is not saved yet; you can come back to it for about 30 minutes. After a server restart, upload again.',parsing_title:'Parsing',stage_upload:'Upload file',stage_queued:'Waiting in queue',stage_parsing:'Reading the route book and matching the map (may take a minute)',
 retry:'Retry',choose_other:'Choose another PDF',new_upload:'Upload another PDF',kept_vehicle:v=>`Your vehicle choice (${v}) is kept; you can retry right away.`,
 fail_title:'Could not parse this PDF',reject_title:'Upload rejected',wait_title:'Cannot process right now',
 result_title:(route,n)=>`${route?`Route ${route} · `:''}${n} run${n===1?'':'s'} found`,generated:d=>`PDF generated ${d}`,
 m_runs:'Runs',m_stops:'Stops',m_riders:'Students',
 unsaved:n=>n?`${n} run${n===1?' is':'s are'} not saved yet. Until saved this is a temporary preview that expires after about 30 minutes or a server restart.`:'Every run in this PDF has been handled.',
 route_missing:'No route number was found in the PDF. Enter it (e.g. V06); it is used when saving, for every run in this PDF.',route_label:'Route',route_ok:'OK',route_set:r=>`Route: ${r} (entered by hand)`,route_change:'Change',st_needs_route:'Enter the route number first',route_first:'Enter the route number above, then compare and save.',route_required:'Enter the route number first.',invalid_route:'A route number may only contain letters, digits, dots and dashes.',operator_unrecognized:'No operator found in the PDF; an administrator must confirm ownership.',map_failed:'Map candidates could not be generated; parsed data can still be checked and saved.',
 st_checking:'Comparing with saved routes…',st_new:'New route · not saved',st_same:'Existing route · same content',st_changed:'Existing route · changed',st_saved:'Draft saved',st_frozen:'Approved · same content',st_kept:'Original kept',st_failed:'Parse failed',st_error:'Comparison failed',
 stops_n:n=>`${n} stops`,riders_n:n=>`${n} students`,met:(jk,sk,o)=>`Met at bus JK ${jk} · SK ${sk}${o?` · other ${o}`:''}`,located:(a,b)=>`${a}/${b} stops located on map`,checks_ok:'Route book totals check out',checks_bad:n=>`${n} route book check note${n===1?'':'s'}`,
 stop_list:n=>`Show stops (${n})`,run_vehicle:'Vehicle for this run',vehicle_unsaved:'Changed in this preview; applied when saved.',
 save_new:'Save as draft',save_hint:'Saving creates a draft; you then confirm stops on the map. It does not approve the route.',saving:'Saving…',
 saved_CREATED:'Saved as a draft.',saved_RESTORED:'You already had a draft with the same content; it is opened instead (no duplicate).',saved_REUSED_FROZEN:'An approved version with the same content exists; no draft was created and it was not changed.',
 open_saved:'Open route to confirm stops',open_approved:'Open the approved route',kept:'The version in use was kept; this upload has no effect.',
 retry_compare:'Retry comparison',compare_failed:'Comparison failed. Please retry.',run_parse_failed:'This run failed to parse and cannot be saved. Check the PDF and upload again.',
 save_failed:'Save failed; retrying will not create a duplicate draft.',
 leave_title:'Some runs are not saved',leave_text:n=>`${n} run${n===1?' is':'s are'} not saved. Within 30 minutes you can come back through Upload in this browser window; after that, or after a server restart, upload again.`,leave_stay:'Stay and continue',leave_go:'Leave anyway',
 context_loading:'Loading authority and company…',context_failed:'Could not load organizations. Please retry.',
 file_required:'Choose a PDF file first.',file_read_failed:'Could not read the selected file. Select the PDF from Google Drive again; if it still fails, download it to your phone and choose it from Downloads.',pdf_required:'Choose a PDF file.',file_too_large:'File exceeds 5 MB.',organization_required:'Choose an authority and company.',vehicle_body_group_required:'Choose a vehicle (use “Unknown” if unsure).',invalid_wheelchair:'Invalid wheelchair setting.',
 synthetic_only:'This server only accepts the test sample, not real route books.',queue_full:'The queue is full. Try again later.',operator_mismatch:'Operator mismatch: this route book belongs to another company. No runs were imported.',
 page_limit:'The PDF has more than 15 pages or none.',text_pdf_required:'A text-based PDF is required; scans and images are not supported.',text_limit:'The PDF contains too much text.',
 unsupported_format:'Format not supported: Voyago and BusPlanner route books are supported. Other formats need a parser configuration added by an administrator.',format_conflict:'Format conflict: two parser configurations claim this file. Please contact an administrator.',
 no_runs:'No runs were found.',parse_failed:'Parsing failed. Check the file and retry.',parse_timeout:'Processing timed out. Try again later.',expired:'The previous result expired (about 30 minutes). Please upload again.',
 storage_disabled:'Saving is not enabled on this server.',baseline_gone:'The version being compared no longer exists. Save again to compare once more.',baseline_version_required:'Review the differences before choosing.',school_year_not_configured:'The current school year is not set up on the server. Contact an administrator.',
 error:'Processing failed. Check the file or retry.'},
fr:{title:'Importer une feuille de route',step_org:'Organisme · entreprise',step_vehicle:'Type de véhicule',step_file:'Feuille de route PDF',authority:'Organisme de transport',operator:'Entreprise / transporteur',
 vehicle:'Type de carrosserie',wheelchair:'Fauteuil roulant',wc_no:'Non',wc_yes:'Oui',wc_unknown:'Inconnu',MINIVAN_short:'Mini van',MINIBUS_short:'Minibus',BIG_YELLOW_short:'Big Yellow',UNKNOWN_short:'Inconnu',
 MINIVAN:'Mini van',MINIBUS:'Minibus',BIG_YELLOW:'Big Yellow',UNKNOWN:'Véhicule inconnu',
 vehicle_hint:'Valeur par défaut pour chaque trajet du PDF; modifiable par trajet après l’analyse.',choose:'Choisir un PDF',file_hint:'Feuille de route PDF · Découpée automatiquement en trajets',no_file:'Aucun fichier choisi',state_ready:'Prêt',state_parsing:'Analyse',state_error:'Erreur',state_rejected:'Refusé',progress_leave:'Retour à la liste des trajets',parsing_file:f=>`Analyse de ${f}`,b_upload:'Envoi',b_queued:'En attente',b_parsing:'Lecture',b_mapping:'Carte',s_uploaded:'PDF envoyé',s_uploading:'Envoi du PDF…',s_queued:'En file d’attente…',s_parsing:'Lecture de la feuille et découpage des trajets…',s_split:(n,c)=>`${n} trajet${n===1?'':'s'} trouvé${n===1?'':'s'} (${c})`,s_mapping:'Vérification des coordonnées des arrêts et des rues…',flash_saved:r=>`${r} enregistré comme brouillon`,limits:'PDF Voyago ou BusPlanner en mode texte, 5 Mo et 15 pages maximum',
 warning:'Le PDF est supprimé après traitement. Les résultats restent disponibles environ 30 minutes; seuls les trajets enregistrés sont conservés sur le serveur.',parse:'Importer et analyser',context_retry:'Recharger',
 nav_routes:'Trajets',nav_upload:'Importer',nav_account:'Compte',desktop:'Aperçu détaillé (ordinateur)',back:'Retour',
 progress_hint:'L’analyse continue en arrière-plan. Ce résultat n’est pas encore enregistré; vous pouvez y revenir pendant environ 30 minutes. Après un redémarrage du serveur, importez de nouveau.',parsing_title:'Analyse en cours',stage_upload:'Envoi du fichier',stage_queued:'En file d’attente',stage_parsing:'Lecture de la feuille et appariement à la carte (peut prendre une minute)',
 retry:'Réessayer',choose_other:'Choisir un autre PDF',new_upload:'Importer un autre PDF',kept_vehicle:v=>`Votre choix de véhicule (${v}) est conservé; vous pouvez réessayer tout de suite.`,
 fail_title:'Impossible d’analyser ce PDF',reject_title:'Import refusé',wait_title:'Traitement impossible pour le moment',
 result_title:(route,n)=>`${route?`Circuit ${route} · `:''}${n} trajet${n===1?'':'s'} trouvé${n===1?'':'s'}`,generated:d=>`PDF généré le ${d}`,
 m_runs:'Trajets',m_stops:'Arrêts',m_riders:'Élèves',
 unsaved:n=>n?`${n} trajet${n===1?' n’est':'s ne sont'} pas encore enregistré${n===1?'':'s'}. Avant l’enregistrement, il s’agit d’un aperçu temporaire qui expire après environ 30 minutes ou un redémarrage du serveur.`:'Tous les trajets de ce PDF ont été traités.',
 route_missing:'Aucun numéro de circuit trouvé dans le PDF. Saisissez-le (ex. V06) ; il sert à l’enregistrement de tous les trajets de ce PDF.',route_label:'Circuit',route_ok:'OK',route_set:r=>`Circuit : ${r} (saisi à la main)`,route_change:'Modifier',st_needs_route:'Saisir d’abord le circuit',route_first:'Saisissez le circuit ci-dessus, puis comparez et enregistrez.',route_required:'Saisissez d’abord le numéro de circuit.',invalid_route:'Le circuit ne peut contenir que lettres, chiffres, points et tirets.',operator_unrecognized:'Aucun transporteur trouvé dans le PDF; un administrateur doit confirmer.',map_failed:'Impossible de générer la carte; les données analysées peuvent quand même être vérifiées et enregistrées.',
 st_checking:'Comparaison avec les trajets enregistrés…',st_new:'Nouveau trajet · non enregistré',st_same:'Trajet existant · identique',st_changed:'Trajet existant · modifié',st_saved:'Brouillon enregistré',st_frozen:'Approuvé · identique',st_kept:'Version conservée',st_failed:'Échec de l’analyse',st_error:'Échec de la comparaison',
 stops_n:n=>`${n} arrêts`,riders_n:n=>`${n} élèves`,met:(jk,sk,o)=>`Accueil au bus JK ${jk} · SK ${sk}${o?` · autres ${o}`:''}`,located:(a,b)=>`${a}/${b} arrêts localisés sur la carte`,checks_ok:'Totaux de la feuille vérifiés',checks_bad:n=>`${n} remarque${n===1?'':'s'} de vérification`,
 stop_list:n=>`Voir les arrêts (${n})`,run_vehicle:'Véhicule de ce trajet',vehicle_unsaved:'Modifié dans cet aperçu; appliqué à l’enregistrement.',
 save_new:'Enregistrer comme brouillon',save_hint:'L’enregistrement crée un brouillon; vous confirmez ensuite les arrêts sur la carte. Le trajet n’est pas approuvé.',saving:'Enregistrement…',
 saved_CREATED:'Enregistré comme brouillon.',saved_RESTORED:'Vous aviez déjà un brouillon identique; il est ouvert à la place (aucun doublon).',saved_REUSED_FROZEN:'Une version approuvée identique existe; aucun brouillon n’a été créé et elle n’a pas été modifiée.',
 open_saved:'Ouvrir le trajet pour confirmer les arrêts',open_approved:'Ouvrir le trajet approuvé',kept:'Version en service conservée; ce dépôt est sans effet.',
 retry_compare:'Relancer la comparaison',compare_failed:'Échec de la comparaison. Réessayez.',run_parse_failed:'Ce trajet n’a pas pu être analysé et ne peut pas être enregistré. Vérifiez le PDF et importez-le de nouveau.',
 save_failed:'Échec de l’enregistrement; réessayer ne crée pas de doublon.',
 leave_title:'Des trajets ne sont pas enregistrés',leave_text:n=>`${n} trajet${n===1?' n’est':'s ne sont'} pas enregistré${n===1?'':'s'}. Pendant 30 minutes, vous pouvez revenir par « Importer » dans cette fenêtre; ensuite, ou après un redémarrage du serveur, il faudra importer de nouveau.`,leave_stay:'Rester et continuer',leave_go:'Quitter quand même',
 context_loading:'Chargement de l’organisme et de l’entreprise…',context_failed:'Impossible de charger les organismes. Réessayez.',
 file_required:'Choisissez d’abord un PDF.',file_read_failed:'Impossible de lire le fichier. Sélectionnez de nouveau le PDF dans Google Drive ; sinon, téléchargez-le sur le téléphone et choisissez-le dans Téléchargements.',pdf_required:'Choisissez un fichier PDF.',file_too_large:'Le fichier dépasse 5 Mo.',organization_required:'Choisissez un organisme et une entreprise.',vehicle_body_group_required:'Choisissez un véhicule (« Inconnu » en cas de doute).',invalid_wheelchair:'Valeur fauteuil roulant invalide.',
 synthetic_only:'Ce serveur n’accepte que l’échantillon de test, pas de vraies feuilles de route.',queue_full:'Trop de tâches. Réessayez plus tard.',operator_mismatch:'Transporteur non conforme : cette feuille appartient à une autre entreprise. Aucun trajet importé.',
 page_limit:'Le PDF dépasse 15 pages ou est vide.',text_pdf_required:'Un PDF textuel est requis; les numérisations ne sont pas prises en charge.',text_limit:'Le PDF contient trop de texte.',
 unsupported_format:'Format non pris en charge : les feuilles Voyago et BusPlanner sont acceptées. Les autres formats nécessitent une configuration ajoutée par un administrateur.',format_conflict:'Conflit de format : deux configurations revendiquent ce fichier. Contactez un administrateur.',
 no_runs:'Aucun trajet trouvé.',parse_failed:'Échec de l’analyse. Vérifiez le fichier et réessayez.',parse_timeout:'Délai dépassé. Réessayez plus tard.',expired:'Le résultat précédent a expiré (environ 30 minutes). Importez de nouveau.',
 storage_disabled:'L’enregistrement n’est pas activé sur ce serveur.',baseline_gone:'La version comparée n’existe plus. Enregistrez de nouveau pour comparer.',baseline_version_required:'Consultez les différences avant de choisir.',school_year_not_configured:'L’année scolaire n’est pas configurée sur le serveur. Contactez un administrateur.',
 error:'Échec du traitement. Vérifiez le fichier ou réessayez.'}};
// Differences against the saved version (PRD 6.0 / 6.3). Same server payload as the desktop page.
const diffWords={
zh:{title:(n,k)=>({PENDING_EFFECTIVE:`与待生效的第 ${n} 版相比`,OWN_DRAFT:`与你的草稿（第 ${n} 版）相比`}[k]||`与正在使用的第 ${n} 版相比`),
 counts:c=>[[c.changed,'有变化'],[c.added,'新增'],[c.removed,'删除'],[c.same,'相同']],status:{changed:'有变化',added:'新增',removed:'删除'},
 change:{time:'时间',students:'学生人数',met_at_bus:'需接车人数',student_list:'学生名单有变化（详情授权后可见）',student_details:'接送安排或备注有变化（详情授权后可见）',roads_before:'到达本站的道路',other:'其他变化'},
 header:'路线信息',fields:{description:'线路说明',frequency:'运行日',h_stops:'站数',h_riders:'学生人数',h_start:'开始时间',h_end:'结束时间',h_distance:'里程',schools:'学校'},
 hidden:h=>`Run 备注有变化（内容授权后可见）：${h.old} 条 → ${h.new} 条`,stu:s=>`${s.total} 人`,stop:n=>`第 ${n} 站`,
 carry:'没有变化的站点沿用原有版本已确认的位置。',ask:'请选择：',keep:'保留原有，不更新',update:'用上传版本更新',update_hint:'更新会建立一份更新草稿，原版本在新版批准前继续使用。',
 same_as:x=>`本次上传与第 ${x.version_no} 版（${{SUPERSEDED:'已被替代',REVOKED:'已撤销',NEEDS_REVIEW:'需重新审核'}[x.lifecycle_state]||'已不在使用'}）内容相同。系统无法从 PDF 判断新旧，请按差异选择。`,
 changed:'比较对象已变化（有人发布或更改了这条路线）。下面是最新的差异，请重新选择。',no_stop_change:'站点没有变化。'},
en:{title:(n,k)=>({PENDING_EFFECTIVE:`Compared with version ${n}, approved and waiting for its date`,OWN_DRAFT:`Compared with your draft (version ${n})`}[k]||`Compared with version ${n}, in use`),
 counts:c=>[[c.changed,'changed'],[c.added,'added'],[c.removed,'removed'],[c.same,'same']],status:{changed:'Changed',added:'Added',removed:'Removed'},
 change:{time:'time',students:'students',met_at_bus:'met-at-bus count',student_list:'student list changed (details after authorisation)',student_details:'pickup arrangements or notes changed (details after authorisation)',roads_before:'roads to this stop',other:'other change'},
 header:'Route information',fields:{description:'description',frequency:'days',h_stops:'stops',h_riders:'students',h_start:'start',h_end:'end',h_distance:'distance',schools:'schools'},
 hidden:h=>`Run comments changed (content shown after authorisation): ${h.old} → ${h.new}`,stu:s=>`${s.total} students`,stop:n=>`Stop ${n}`,
 carry:'Unchanged stops keep the positions confirmed in the earlier version.',ask:'Choose:',keep:'Keep the existing version',update:'Update with this upload',update_hint:'Updating creates an update draft; the existing version stays in use until the new one is approved.',
 same_as:x=>`This upload matches version ${x.version_no} (${{SUPERSEDED:'superseded',REVOKED:'withdrawn',NEEDS_REVIEW:'needs review again'}[x.lifecycle_state]||'no longer in use'}). A PDF cannot show whether it is older or newer; choose from the differences.`,
 changed:'The version being compared has changed (someone published or changed this route). These are the current differences; please choose again.',no_stop_change:'No stop changes.'},
fr:{title:(n,k)=>({PENDING_EFFECTIVE:`Comparé à la version ${n}, approuvée et en attente de sa date`,OWN_DRAFT:`Comparé à votre brouillon (version ${n})`}[k]||`Comparé à la version ${n}, en service`),
 counts:c=>[[c.changed,'modifiés'],[c.added,'ajoutés'],[c.removed,'supprimés'],[c.same,'identiques']],status:{changed:'Modifié',added:'Ajouté',removed:'Supprimé'},
 change:{time:'heure',students:'élèves',met_at_bus:'accueil au bus',student_list:'liste d’élèves modifiée (détails après autorisation)',student_details:'consignes ou notes modifiées (détails après autorisation)',roads_before:'rues jusqu’à l’arrêt',other:'autre modification'},
 header:'Informations du trajet',fields:{description:'description',frequency:'jours',h_stops:'arrêts',h_riders:'élèves',h_start:'début',h_end:'fin',h_distance:'distance',schools:'écoles'},
 hidden:h=>`Commentaires du trajet modifiés (contenu visible après autorisation) : ${h.old} → ${h.new}`,stu:s=>`${s.total} élèves`,stop:n=>`Arrêt ${n}`,
 carry:'Les arrêts inchangés gardent les positions confirmées dans la version précédente.',ask:'Choisissez :',keep:'Garder la version existante',update:'Mettre à jour avec ce dépôt',update_hint:'La mise à jour crée un brouillon; la version existante reste en service jusqu’à l’approbation de la nouvelle.',
 same_as:x=>`Ce dépôt est identique à la version ${x.version_no} (${{SUPERSEDED:'remplacée',REVOKED:'retirée',NEEDS_REVIEW:'à revalider'}[x.lifecycle_state]||'plus en service'}). Un PDF ne permet pas de savoir s’il est plus ancien ou plus récent; choisissez d’après les différences.`,
 changed:'La version comparée a changé (quelqu’un a publié ou modifié ce trajet). Voici les différences actuelles; veuillez choisir de nouveau.',no_stop_change:'Aucun arrêt modifié.'}};

let lang='zh';
try{const saved=localStorage.getItem('school-nav-lang');if(words[saved])lang=saved;}catch(e){}
let jobStatus='',runsFound=null,data=null,currentJob=null,busy=false,statusKey='',statusError=false,orgContext=null,fileLabel='',uploadStarted=0,failure=null,stage='upload',pendingLeave=null;
const $=s=>document.querySelector(s),W=()=>words[lang],D=()=>diffWords[lang];
const t=k=>{const v=W()[k];return typeof v==='string'?v:W().error;};
function el(tag,text,cls){const n=document.createElement(tag);if(text!==undefined&&text!==null)n.textContent=text;if(cls)n.className=cls;return n;}
function status(key,error=false){statusKey=key;statusError=error;$('#status').textContent=key?t(key):'';$('#status').className=error?'error':'';}
const toLogin=()=>{location.href='/school-nav/login';};
const vehicleName=(body,wc)=>`${W()[body]||body}${wc===true?` · ♿ ${W().wc_yes}`:''}`;

// ---- Upload kept for this tab: same sessionStorage key and shape as the desktop page, so either page can resume it.
const UPLOAD_KEY='school-nav-upload',UPLOAD_TTL=30*60*1000;
function readUpload(){try{return JSON.parse(sessionStorage.getItem(UPLOAD_KEY)||'null');}catch(e){return null;}}
function forgetUpload(){try{sessionStorage.removeItem(UPLOAD_KEY);}catch(e){}}
const needsRoute=()=>!!data&&!data.header?.route&&!data._route;
function rememberUpload(){if(!currentJob)return;try{sessionStorage.setItem(UPLOAD_KEY,JSON.stringify({id:currentJob.id,token:currentJob.token,created:uploadStarted,selected:0,file:fileLabel,route:data?._route||null,
 runs:(data?.runs||[]).map(r=>({vehicle:r.vehicle?.source==='run_override'?{body_group:r.vehicle.body_group,wheelchair_accessible:r.vehicle.wheelchair_accessible}:null,saved:r._saved||null,frozen:!!r._frozen,kept:r._state==='kept'}))}));}catch(e){}}
const versionLink=id=>'/school-nav/version?id='+encodeURIComponent(id)+'&from=upload';

// ---- Organisation context
function fillOrg(){if(!orgContext)return;const a=$('#authority'),o=$('#operator');
 if(!a.options.length){orgContext.authorities.forEach(x=>{const opt=el('option',`${x.code} · ${x.name}`);opt.value=x.code;a.append(opt);});if(orgContext.default_authority)a.value=orgContext.default_authority;}
 const ops=orgContext.operators.filter(x=>(x.authorities||[]).includes(a.value)),keep=o.value;o.replaceChildren();
 ops.forEach(x=>{const opt=el('option',x.name);opt.value=x.code;o.append(opt);});
 if(ops.some(x=>x.code===keep))o.value=keep;else if(ops.some(x=>x.code===orgContext.default_operator))o.value=orgContext.default_operator;
 const auth=orgContext.authorities.find(x=>x.code===a.value);$('#org-line').textContent=auth?.name||a.value;
 $('#org-card').hidden=orgContext.authorities.length<2&&ops.length<2;}  // nothing to choose: shown in the header only
$('#authority').onchange=fillOrg;$('#operator').onchange=fillOrg;
async function loadOrgContext(){orgContext=null;$('#submit').disabled=true;$('#org-retry').hidden=true;if(!statusKey)status('context_loading');
 try{const res=await fetch('/school-nav/api/context');if(res.status===401)return toLogin();if(!res.ok)throw new Error();
  const c=await res.json();if(!c.authorities?.length||!c.operators?.length)throw new Error();
  orgContext=c;$('#authority').replaceChildren();$('#operator').replaceChildren();fillOrg();if(statusKey==='context_loading'||statusKey==='context_failed')status('');}
 catch(e){orgContext=null;status('context_failed',true);$('#org-card').hidden=false;$('#org-retry').hidden=false;}  // the retry lives in the organisation card
 finally{$('#submit').disabled=busy||!orgContext;}}
$('#org-retry').onclick=loadOrgContext;

// ---- File picker
function showFile(){const f=$('#file').files[0];
 $('#file-name').textContent=f?f.name:t('no_file');$('#file-meta').textContent=f?t('file_hint'):t('limits');
 $('#file-button').textContent=t(f?'choose_other':'choose');$('.file-pick').classList.toggle('chosen',!!f);}
// Read the file as soon as it is chosen (same fix as the desktop page, PR 11): a cloud-provider File
// (Google Drive, iCloud) can become unreadable before the upload, so the upload sends a byte-backed Blob.
let uploadSelection=null;
function snapshotUploadFile(file){
 if(uploadSelection?.reader?.readyState===1)uploadSelection.reader.abort();
 if(!file){uploadSelection=null;return null;}
 const selection={file,reader:null,promise:null};uploadSelection=selection;
 selection.promise=new Promise(resolve=>{
  if(file.size>5*1024*1024){resolve({error:'file_too_large'});return;}
  try{const reader=new FileReader();selection.reader=reader;
   reader.onerror=reader.onabort=()=>resolve({error:'file_read_failed'});
   reader.onload=()=>{const bytes=reader.result;
    if(!bytes||!bytes.byteLength){resolve({error:'file_read_failed'});return;}
    if(bytes.byteLength>5*1024*1024){resolve({error:'file_too_large'});return;}
    resolve({blob:new Blob([bytes],{type:'application/pdf'}),name:file.name||'route.pdf'});};
   reader.readAsArrayBuffer(file);  // start synchronously, before the change handler returns
  }catch(e){resolve({error:'file_read_failed'});}});
 return selection;}
$('#file').onchange=()=>{snapshotUploadFile($('#file').files[0]);showFile();if(statusError)status('');};

// ---- Phases: form → progress → results | failure
// The design keeps the choices visible (read-only) while parsing; the header chips name the state.
let shown='form';
function phase(name){shown=name;$('#form').hidden=name==='results';$('#form').inert=name==='progress';$('#submit').hidden=name==='progress';
 $('#progress').hidden=name!=='progress';$('#failure').hidden=name!=='failure';$('#results').hidden=name!=='results';
 if(name!=='failure')failure=null;renderState();}
function renderState(){const now=shown==='progress'?'parsing':shown==='failure'?(failure==='operator_mismatch'?'rejected':'error'):shown==='form'?'ready':'';
 $('#state').hidden=!now;document.querySelectorAll('#state span').forEach(n=>n.classList.toggle('on',n.dataset.state===now));}
// Real stages only (upload, queue, parse, map); the bar marks the stage, it is not a percentage estimate.
function renderProgress(){const M=W(),order=['upload','queued','parsing','mapping'],at=Math.max(0,order.indexOf(stage));
 $('#progress-title').textContent=fileLabel?M.parsing_file(fileLabel):t('parsing_title');$('#stage-badge').textContent=t('b_'+order[at]);
 $('#stage-fill').style.width=`${[12,30,55,80][at]}%`;
 // Leaving is offered only once the server has the job and this tab has its recovery record.
 $('#progress-leave').hidden=!currentJob||!readUpload();
 const items=[];if(at===0)items.push([M.s_uploading,'current']);else items.push([M.s_uploaded,'done']);
 if(at===1)items.push([M.s_queued,'current']);
 if(at===2)items.push([M.s_parsing,'current']);
 if(at===3){const codes=runsFound||[];items.push([M.s_split(codes.length,codes.join(', ')),'done'],[M.s_mapping,'current']);}
 $('#stages').replaceChildren(...items.map(([text,cls])=>{const li=el('li',text,cls);if(cls==='current')li.setAttribute('aria-current','step');return li;}));}
function renderFailure(){if(!failure)return;const code=failure;
 const rejected=code==='operator_mismatch',waiting=code==='queue_full'||code==='parse_timeout';
 $('#failure').classList.toggle('rejected',rejected);
 $('#failure-title').textContent=t(rejected?'reject_title':waiting?'wait_title':'fail_title');
 $('#failure-text').textContent=t(Object.hasOwn(W(),code)?code:'error');
 const f=$('#form').elements;$('#failure-kept').textContent=W().kept_vehicle(vehicleName(f.vehicle_body_group.value,{true:true,false:false}[f.wheelchair_accessible.value]));
 $('#retry').hidden=rejected||!$('#file').files[0];}
function fail(code){failure=code;phase('failure');forgetUpload();renderFailure();$('#failure').scrollIntoView({block:'start'});}

async function submitUpload(){if(busy)return;const file=$('#file').files[0],f=$('#form').elements;
 if(!file){status('file_required',true);return;}if(file.size>5*1024*1024){status('file_too_large',true);return;}
 if(!f.authority.value||!f.operator.value){status('organization_required',true);return;}
 busy=true;$('#submit').disabled=true;data=null;currentJob=null;forgetUpload();uploadStarted=Date.now();fileLabel=file.name;status('');stage='upload';phase('progress');renderProgress();window.scrollTo(0,0);
 try{const selection=uploadSelection?.file===file?uploadSelection:snapshotUploadFile(file),ready=await selection.promise;if(ready.error)throw new Error(ready.error);
  const body=new FormData();body.append('file',ready.blob,ready.name);for(const name of ['authority','operator','vehicle_body_group','wheelchair_accessible'])body.append(name,f[name].value);
  const res=await fetch('/school-nav/api/uploads',{method:'POST',body});if(res.status===401)return toLogin();
  const result=await res.json().catch(()=>({}));if(!res.ok)throw new Error(result.error);
  currentJob={id:result.job_id,token:result.job_token};stage='queued';runsFound=null;rememberUpload();renderProgress();
  await waitForJob(currentJob);
 }catch(e){currentJob=null;data=null;fail(e.message||'error');}
 finally{busy=false;$('#submit').disabled=!orgContext;}}
async function waitForJob(job){
 for(let i=0;i<240;i++){await new Promise(r=>setTimeout(r,500));if(currentJob!==job)return;
  const poll=await fetch(`/school-nav/api/jobs/${encodeURIComponent(job.id)}`,{headers:{'X-Job-Token':job.token},cache:'no-store'});
  if(poll.status===401)return toLogin();const body=await poll.json().catch(()=>({}));if(!poll.ok)throw new Error(body.error);
  if(body.status==='failed')throw new Error(body.result?.error);
  if(body.runs_found)runsFound=body.runs_found;
  if((body.status==='parsing'||body.status==='mapping')&&stage!==body.status){stage=body.status;renderProgress();}
  if(body.result){data=body.result;if(!data.runs?.length)throw new Error('no_runs');data.runs.forEach(r=>{r._state=r.status==='parse_failed'?'failed':'checking';});
   showResults();await Promise.all(data.runs.map(compareRun));return;}}
 throw new Error('parse_timeout');}
$('#form').onsubmit=e=>{e.preventDefault();submitUpload();};
$('#retry').onclick=submitUpload;
$('#choose-other').onclick=()=>{phase('form');$('#file').value='';showFile();$('#file').click();};
$('#new-upload').onclick=()=>{const go=()=>{data=null;currentJob=null;forgetUpload();$('#file').value='';showFile();phase('form');status('');window.scrollTo(0,0);};
 if(unsavedCount())askLeave(go);else go();};

// ---- Results
function showResults(){phase('results');render();}
function unsavedCount(){return data?data.runs.filter(r=>!['failed','saved','frozen','same','kept'].includes(r._state)).length:0;}
const sum=(list,f)=>list.reduce((n,x)=>n+(Number(f(x))||0),0);
function render(){if(!data)return;const runs=data.runs,M=W();
 $('#result-title').textContent=M.result_title(data.header?.route,runs.length);
 $('#result-file').textContent=[fileLabel,data.generated?M.generated(data.generated):''].filter(Boolean).join(' · ');
 const metrics=$('#metrics');metrics.replaceChildren();
 [[runs.length,M.m_runs],[sum(runs,r=>r.stops?.length),M.m_stops],[sum(runs,r=>r.stops?sum(r.stops,s=>s.student_summary?.total):0),M.m_riders]].forEach(([n,l])=>{const b=el('div',undefined,'metric');b.append(el('strong',String(n)),el('span',l));metrics.append(b);});
 const notes=$('#result-notes');notes.replaceChildren();const ctx=data.upload_context;
 if(!data.header?.route)notes.append(routeBox());
 if(ctx&&ctx.operator_check!=='match')notes.append(el('p',M.operator_unrecognized,'inline-warn'));
 if(data.map_error)notes.append(el('p',M.map_failed,'inline-warn'));
 const n=unsavedCount();$('#unsaved-note').textContent=M.unsaved(n);$('#unsaved-note').classList.toggle('done-note',!n);
 $('#run-list').replaceChildren(...runs.map(runCard));rememberUpload();}

// No route number in the PDF: the person types it once for this upload; the server records it as entered by hand.
function routeBox(){const M=W(),box=el('div',undefined,'route-box');
 if(data._route&&!data._editRoute){const change=el('button',M.route_change,'btn btn-outline');change.type='button';
  change.disabled=data.runs.some(r=>['saved','frozen','kept'].includes(r._state));
  change.onclick=()=>{data._editRoute=true;render();};box.append(el('p',M.route_set(data._route),'inline-ok'),change);return box;}
 const input=el('input');input.type='text';input.maxLength=16;input.placeholder='V06';input.value=data._route||'';input.setAttribute('aria-label',M.route_label);
 const ok=el('button',M.route_ok,'btn btn-primary'),msg=el('p','','inline-error');ok.type='button';
 const apply=()=>{const v=input.value.replace(/\s+/g,'').toUpperCase();
  if(!/^[A-Z0-9][A-Z0-9.-]{0,15}$/.test(v)){msg.textContent=M.invalid_route;return;}
  data._route=v;data._editRoute=false;data.runs.forEach(r=>{r._saveKey=null;r._decisionKey=null;});rememberUpload();
  Promise.all(data.runs.filter(r=>['needs_route','new','changed','same','error','checking'].includes(r._state)).map(compareRun));};
 ok.onclick=apply;input.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();apply();}};
 const row=el('div',undefined,'pair');row.append(input,ok);
 box.append(el('p',M.route_missing,'inline-warn'),el('span',M.route_label,'field-label'),row,msg);return box;}

const BADGE={needs_route:['draft','st_needs_route'],checking:['info','st_checking'],new:['new','st_new'],same:['active','st_same'],changed:['draft','st_changed'],saved:['active','st_saved'],frozen:['active','st_frozen'],kept:['muted','st_kept'],failed:['error','st_failed'],error:['error','st_error']};
function runCard(r){const M=W(),card=el('article',undefined,'run-card upload-run'),[tone,label]=BADGE[r._state]||BADGE.checking;card.dataset.state=r._state;
 const head=el('div',undefined,'card-head'),left=el('div'),title=el('div',undefined,'run-title');title.append(el('h2',r.run||'—'));
 left.append(title,el('p',[r.description,r.frequency].filter(Boolean).join(' · ')||'—','school-name'));
 const badge=el('span',undefined,`status-badge status-${tone}`);if(r._state==='checking')badge.append(el('i',undefined,'spinner'));badge.append(document.createTextNode(M[label]));head.append(left,badge);card.append(head);
 if(r._state==='failed'){card.append(el('p',M.run_parse_failed,'inline-error'));return card;}
 const stops=r.stops||[],riders=sum(stops,s=>s.student_summary?.total),jk=sum(stops,s=>s.student_summary?.met_at_bus?.JK),sk=sum(stops,s=>s.student_summary?.met_at_bus?.SK),other=sum(stops,s=>s.student_summary?.met_at_bus?.OTHER);
 const meta=el('div',undefined,'card-meta');[r.h_start&&r.h_end?`${r.h_start} – ${r.h_end}`:r.h_start,M.stops_n(stops.length),M.riders_n(riders),r.h_distance].filter(Boolean).forEach((x,i)=>{if(i)meta.append(el('span',undefined,'meta-divider'));meta.append(el('span',x));});card.append(meta);
 if(r.schools)card.append(el('p',r.schools,'school-line'));
 const facts=el('div',undefined,'facts');
 if(jk||sk||other)facts.append(el('span',M.met(jk,sk,other),'fact fact-warn'));
 if(r.map)facts.append(el('span',M.located(r.map.located_stops??0,r.map.total_stops??stops.length),'fact'));
 const notes=(r.checks?.issues?.length||0)+(r.checks?.warnings?.length||0)+(r.parser_issue_count||0);
 facts.append(el('span',r.checks?.ok&&!notes?M.checks_ok:M.checks_bad(notes||1),r.checks?.ok&&!notes?'fact fact-ok':'fact fact-warn'));card.append(facts);
 const list=el('details',undefined,'stop-list');list.append(el('summary',M.stop_list(stops.length)));const ol=el('ol');
 for(const s of stops){const li=el('li');li.append(el('span',String(s.seq),'seq'),el('span',s.name||'—','stop-name'),el('span',[s.time,s.student_summary?.total?M.riders_n(s.student_summary.total):''].filter(Boolean).join(' · '),'stop-meta'));ol.append(li);}
 list.append(ol);card.append(list);
 card.append(actionBox(r));return card;}

function vehicleRow(r){const M=W(),row=el('div',undefined,'run-vehicle'),body=el('select'),wc=el('select');body.setAttribute('aria-label',M.vehicle);wc.setAttribute('aria-label',M.wheelchair);
 ['BIG_YELLOW','MINIBUS','MINIVAN','UNKNOWN'].forEach(v=>{const o=el('option',M[v]);o.value=v;o.selected=r.vehicle.body_group===v;body.append(o);});
 [['false',false,'wc_no'],['true',true,'wc_yes'],['unknown',null,'wc_unknown']].forEach(([v,val,k])=>{const o=el('option',`${M.wheelchair}: ${M[k]}`);o.value=v;o.selected=r.vehicle.wheelchair_accessible===val;wc.append(o);});
 const note=el('p',r.vehicle.source==='run_override'?M.vehicle_unsaved:'','hint');
 const changed=()=>{r._saveKey=null;r.vehicle.source='run_override';note.textContent=M.vehicle_unsaved;rememberUpload();};
 body.onchange=()=>{r.vehicle.body_group=body.value;changed();};wc.onchange=()=>{r.vehicle.wheelchair_accessible=({unknown:null,true:true,false:false})[wc.value];changed();};
 const label=el('span',M.run_vehicle,'field-label'),pair=el('div',undefined,'pair');pair.append(body,wc);row.append(label,pair,note);return row;}

function actionBox(r){const M=W(),box=el('div',undefined,'run-action');
 if(r._state==='checking')return box;
 if(r._state==='needs_route'){box.append(el('p',M.route_first,'hint'));return box;}
 if(r._state==='error'){const b=el('button',M.retry_compare,'btn btn-outline btn-block');b.type='button';b.onclick=()=>compareRun(r);box.append(el('p',t(r._error&&Object.hasOwn(M,r._error)?r._error:'compare_failed'),'inline-error'),b);return box;}
 if(r._state==='kept'){box.append(el('p',M.kept,'hint'));return box;}
 if(r._state==='saved'||r._state==='frozen'||r._state==='same'){if(r._msg)box.append(el('p',t(r._msg),'inline-ok'));const a=el('a',r._frozen?M.open_approved:M.open_saved,'btn btn-primary btn-block');a.href=versionLink(r._saved);box.append(a);return box;}
 const msg=el('p',r._msg?t(r._msg):'',r._msgError?'inline-error':'hint');
 if(r.vehicle)box.append(vehicleRow(r));
 if(r._state==='changed'&&r._diff){box.append(diffPanel(r,msg));box.append(msg);return box;}
 const save=el('button',M.save_new,'btn btn-primary btn-block');save.type='button';save.onclick=()=>saveRun(r,undefined,[save],msg);
 if(!r._msg)msg.textContent=M.save_hint;box.append(save,msg);return box;}

function diffPanel(r,msg){const d=r._diff,X=D(),box=el('div',undefined,'run-diff');
 if(r._baselineChanged)box.append(el('p',X.changed,'inline-error'));
 box.append(el('h3',X.title(d.active_version_no,d.baseline)));
 const chips=el('div',undefined,'diff-counts');for(const [n,l] of X.counts(d.counts||{}))if(n)chips.append(el('span',`${n} ${l}`,'fact'));box.append(chips);
 if(d.same_as)box.append(el('p',X.same_as(d.same_as),'hint'));
 if(d.header?.length){const h=el('div',undefined,'diff-block');h.append(el('h4',X.header));const ul=el('ul');
  for(const x of d.header)ul.append(el('li',x.hidden?X.hidden(x):`${X.fields[x.field]||x.field}: ${x.old??'—'} → ${x.new??'—'}`));h.append(ul);box.append(h);}
 const changes=(d.stops||[]).filter(x=>x.status!=='same'),ul=el('ul',undefined,'diff-stops');
 for(const x of changes){const s=x.new||x.old,li=el('li',undefined,'diff-'+x.status),top=el('div',undefined,'diff-top');
  top.append(el('span',X.status[x.status]||x.status,'diff-tag'),el('strong',`${X.stop(s.seq)} · ${s.name||'—'}`));li.append(top);
  if(x.status==='changed'){const lines=el('ul',undefined,'diff-lines');for(const c of x.changes||[]){
    let text=X.change[c]||X.change.other;
    if(c==='time')text=`${X.change.time}: ${x.old?.time||'—'} → ${x.new?.time||'—'}`;
    else if(c==='students')text=`${X.change.students}: ${X.stu(x.old.students)} → ${X.stu(x.new.students)}`;
    else if(c==='met_at_bus'){const m=v=>`JK ${v.students.met_at_bus.JK} · SK ${v.students.met_at_bus.SK}`;text=`${X.change.met_at_bus}: ${m(x.old)} → ${m(x.new)}`;}
    lines.append(el('li',text));}li.append(lines);}
  else li.append(el('p',[s.time,X.stu(s.students)].filter(Boolean).join(' · '),'hint'));
  ul.append(li);}
 if(changes.length)box.append(ul);else box.append(el('p',X.no_stop_change,'hint'));
 box.append(el('p',X.carry,'hint'),el('p',X.ask,'ask'));
 const keep=el('button',X.keep,'btn btn-outline btn-block'),update=el('button',X.update,'btn btn-primary btn-block');keep.type=update.type='button';
 keep.onclick=()=>saveRun(r,'KEEP',[keep,update],msg);update.onclick=()=>saveRun(r,'UPDATE',[keep,update],msg);
 const actions=el('div',undefined,'diff-actions');actions.append(update,keep);box.append(actions,el('p',X.update_hint,'hint'));return box;}

async function saveRun(r,decision,buttons,msg){if(!currentJob)return;buttons.forEach(b=>b.disabled=true);msg.textContent=t('saving');msg.className='hint';
 // One key per attempt of this Run and choice: a retry after a lost response returns the original receipt.
 const keyName=decision?'_decisionKey':'_saveKey';r[keyName]=r[keyName]||crypto.randomUUID();
 try{const index=data.runs.indexOf(r),res=await fetch(`/school-nav/api/jobs/${encodeURIComponent(currentJob.id)}/runs/${index}/save`,{method:'POST',
   headers:{'Content-Type':'application/json','X-Job-Token':currentJob.token,'Idempotency-Key':r[keyName]},
   body:JSON.stringify({body_group:r.vehicle.body_group,wheelchair_accessible:r.vehicle.wheelchair_accessible,decision,baseline_version_id:decision?r._diff.baseline_version_id:undefined,route:data._route||undefined})});
  if(res.status===401)return toLogin();const body=await res.json().catch(()=>({}));if(!res.ok)throw new Error(body.error);
  r._msgError=false;
  if(body.outcome==='NEEDS_DECISION'&&body.baseline_changed){  // never act on a baseline the person has not seen
   r._decisionKey=null;r._saveKey=null;r._baselineChanged=true;r._diff=body.differences;
   if(body.differences)r._state='changed';else{r._state='new';r._msg='baseline_gone';r._msgError=true;}render();return;}
  if(body.outcome==='NEEDS_DECISION'){r._state='changed';r._diff=body.differences;render();return;}
  if(body.outcome==='KEPT'&&body.content_state!=='DRAFT'){r._state='kept';r._diff=null;render();return;}
  r._saved=body.version_id;r._frozen=body.content_state==='FROZEN';r._diff=null;
  r._state=r._frozen?'frozen':'saved';r._msg=body.outcome==='KEPT'?'saved_RESTORED':'saved_'+body.outcome;
  if(body.outcome==='CREATED')try{sessionStorage.setItem('school-nav-flash',JSON.stringify({kind:'saved',run:r.run,at:Date.now()}));}catch(e){}
  render();}
 catch(e){msg.textContent=t(e.message&&Object.hasOwn(W(),e.message)?e.message:'save_failed');msg.className='inline-error';buttons.forEach(b=>b.disabled=false);}}

async function compareRun(r){const job=currentJob;if(!job||r._state==='failed')return;
 if(needsRoute()){r._state='needs_route';render();return;}  // the server files a Run under its route number
 const savedHere=r._state==='saved'?r._saved:null;r._state='checking';render();
 try{const index=data.runs.indexOf(r),res=await fetch(`/school-nav/api/jobs/${encodeURIComponent(job.id)}/runs/${index}/compare`,{method:'POST',
   headers:{'Content-Type':'application/json','X-Job-Token':job.token,'Idempotency-Key':crypto.randomUUID()},
   body:JSON.stringify({body_group:r.vehicle?.body_group,wheelchair_accessible:r.vehicle?.wheelchair_accessible,route:data._route||undefined})});
  if(res.status===401)return toLogin();const body=await res.json().catch(()=>({}));if(!res.ok)throw new Error(body.error);
  if(currentJob!==job)return;
  if(body.outcome==='NEEDS_DECISION'){r._state='changed';r._diff=body.differences;}
  else if(body.outcome==='NEW'){r._state='new';}
  else if(body.version_id){r._saved=body.version_id;r._frozen=body.content_state==='FROZEN';
   r._state=body.version_id===savedHere?'saved':r._frozen?'frozen':'same';r._msg=body.version_id===savedHere?'saved_CREATED':'saved_'+body.outcome;}
  else r._state='new';
 }catch(e){if(currentJob===job){r._state='error';r._error=e.message;}}
 finally{if(currentJob===job)render();}}

async function restoreUpload(){const saved=readUpload();if(!saved||data||busy)return;
 if(!saved.id||!saved.token||!(Date.now()-saved.created<UPLOAD_TTL)){forgetUpload();status('expired',true);return;}
 try{const res=await fetch(`/school-nav/api/jobs/${encodeURIComponent(saved.id)}`,{headers:{'X-Job-Token':saved.token},cache:'no-store'});
  if(res.status===401)return toLogin();const job=await res.json().catch(()=>({}));
  if(!res.ok)throw new Error(res.status===410||res.status===404?'expired':'error');
  if(job.status==='failed'){forgetUpload();fileLabel=saved.file||'';fail(job.result?.error||'error');return;}
  if(data||busy)return;  // a new upload started meanwhile
  currentJob={id:saved.id,token:saved.token};uploadStarted=saved.created;fileLabel=saved.file||'';
  if(!job.result?.runs){  // still parsing: show the progress and keep waiting
   busy=true;stage=job.status==='queued'?'queued':job.status||'parsing';runsFound=job.runs_found||null;phase('progress');renderProgress();
   try{await waitForJob(currentJob);}catch(e){currentJob=null;data=null;fail(e.message||'error');}finally{busy=false;$('#submit').disabled=!orgContext;}return;}
  data=job.result;data._route=saved.route||null;
  data.runs.forEach((r,i)=>{const s=(saved.runs||[])[i]||{};
   if(s.vehicle&&r.vehicle)Object.assign(r.vehicle,s.vehicle,{source:'run_override'});
   if(r.status==='parse_failed')r._state='failed';
   else if(s.kept)r._state='kept';
   else if(s.saved){r._saved=s.saved;r._frozen=s.frozen;r._state=s.frozen?'frozen':'saved';}
   else r._state='checking';});
  showResults();
  // Compare again: the server says which Runs are saved now (also ones saved or edited since).
  await Promise.all(data.runs.filter(r=>r._state==='checking'||r._state==='saved').map(compareRun));
 }catch(e){forgetUpload();status(e.message==='expired'?'expired':'error',true);}}

// ---- Leaving with unsaved runs (UI-DESIGN part 3 §1)
const leave=$('#leave');
function askLeave(go){pendingLeave=go;$('#leave-text').textContent=W().leave_text(unsavedCount());if(leave.showModal)leave.showModal();else leave.setAttribute('open','');}
const closeLeave=()=>{pendingLeave=null;leave.close?leave.close():leave.removeAttribute('open');};
$('#leave-stay').onclick=closeLeave;
$('#leave-go').onclick=()=>{const go=pendingLeave;closeLeave();if(go)go();};
leave.addEventListener('click',e=>{if(e.target===leave)closeLeave();});
document.querySelectorAll('a[data-leave]').forEach(a=>a.addEventListener('click',e=>{if(!unsavedCount())return;e.preventDefault();askLeave(()=>{location.href=a.href;});}));

// ---- Language
function applyLanguage(){document.documentElement.lang=lang==='zh'?'zh-CN':lang;document.title=`${t('title')} · ${lang==='zh'?'校车导航':lang==='fr'?'Navigation scolaire':'School bus navigation'}`;
 for(const n of document.querySelectorAll('[data-i18n]')){const v=W()[n.dataset.i18n];if(typeof v==='string')n.textContent=v;}
 $('#back').setAttribute('aria-label',t('back'));showFile();if(statusKey)status(statusKey,statusError);
 if(!$('#progress').hidden)renderProgress();if(failure)renderFailure();renderState();render();}

phase('form');applyLanguage();loadOrgContext();restoreUpload();
