# ComfyUI-PH3-Image-Tool v0.9.4

<img width="1628" height="708" alt="download_4" src="https://github.com/user-attachments/assets/6d78368d-3b06-4013-a2f0-5a4290d75b0d" />


P-H3 ImageまたはMiniMax-H3-Imageによる1枚画像の生成と、文字・吹き出し・画像を重ねて編集するComfyUIカスタムノードです。ノードの **Open PH3 Image Tool** から同じ編集画面で作業します。

A single-image generation and layered editor for ComfyUI with P-H3 Image and MiniMax-H3-Image. Generate, edit selected regions, add editable text and speech bubbles, and export the composition in one workspace.

## インストール・更新

使う生成モデルに応じて、ComfyUI本体を以下のバージョン以上にしてください。

Use the following minimum ComfyUI version for your selected model.

| 生成モデル / Generation model | 最低ComfyUIバージョン / Minimum version | モデル配布先 / Model downloads |
|---|---|---|
| **P-H3 Image** | [v0.44.0](https://github.com/Comfy-Org/ComfyUI/releases/tag/v0.44.0) | [MiniMax-H3 FL2VAベース / FL2VA base](https://huggingface.co/Comfy-Org/MiniMax-H3/tree/main/diffusion_models)、[P-H3用LoRA・テキストエンコーダー・VAE / P-H3 LoRA, text encoder and VAE](https://huggingface.co/PrunaAI/P-H3-Image-Comfy) |
| **MiniMax-H3-Image** | [v0.45.0](https://github.com/Comfy-Org/ComfyUI/releases/tag/v0.45.0) | [画像モデル・VAE / Image model and VAE](https://huggingface.co/Comfy-Org/MiniMax-H3-Image)、[Qwen3-VLテキストエンコーダー / Qwen3-VL text encoder](https://huggingface.co/Comfy-Org/MiniMax-H3/tree/main/text_encoders) |

[Releases](https://github.com/ukr8b3g-cmyk/ComfyUI-PH3-Image-Tool/releases)からZIPを取得し、中の`ComfyUI-PH3-Image-Tool`フォルダーを`ComfyUI/custom_nodes/`へ配置します。Gitで導入する場合:

```sh
cd ComfyUI/custom_nodes
git clone https://github.com/ukr8b3g-cmyk/ComfyUI-PH3-Image-Tool.git
```

更新前にエディターとComfyUIワークフローを保存し、必要なら`.ph3tool`プロジェクトも書き出してください。既存フォルダーへ更新後、**ComfyUIを再起動してCtrl+F5**。右下の表示は **0.9.4** です。

**`ComfyUI/user/default/ph3_image_tool/` の作品データは削除しないでください。** v0.9.4のノード出力は image（合成画像）と alpha（不透明度）です。画像はエディターの［画像を追加］で取り込みます。旧版の image 入力と selection 出力への配線は削除されます。エディター内では引き続き選択範囲を使えます。モデル・フォント・利用者作品は配布ZIPに含めません。

Install the ZIP's inner folder under `ComfyUI/custom_nodes/`, or clone the repository there. Save projects before upgrading, preserve `user/default/ph3_image_tool`, restart ComfyUI, then hard-refresh the browser. On main, import images with **Add image**. The node outputs the composite image and its alpha mask. Links to the former image input and selection output are removed when opening older workflows.

## 最初の操作

1. ノード検索で **PH3 Image Tool** を追加するか、[P-H3 Image用](examples/PH3_Image_Tool_P-H3_Image.json) または [MiniMax-H3-Image用](examples/PH3_Image_Tool_MiniMax-H3-Image.json) のワークフローを読み込みます。
2. キューを実行する前にノードの **Open PH3 Image Tool** を開きます。
3. **設定 → 画像モデル → 生成モデル** で **P-H3 Image** または **MiniMax-H3-Image** を選び、モデル本体・テキストエンコーダー・VAEを指定します。P-H3 ImageではImage LoRAも指定します。追加LoRAは2枠、初期OFF、強度調整付きです。生成モデルの自動取得は行いません。
4. 画像を読み込むか、新規キャンバスから生成します。候補を確認して新しいレイヤーとして適用します。
5. **保存・ノードへ適用** は再編集可能な作品とノード出力を保存します。**画像書出し** は見た目の合成結果、**プロジェクト書出し** は画像と編集状態を含む`.ph3tool`です。

Load the [P-H3 Image](examples/PH3_Image_Tool_P-H3_Image.json) or [MiniMax-H3-Image](examples/PH3_Image_Tool_MiniMax-H3-Image.json) workflow. Open the editor before queueing the outer workflow. In **Settings → Image models → Generation model**, choose **P-H3 Image** or **MiniMax-H3-Image** and select the installed model, text encoder and VAE. For P-H3 Image, also select the Image LoRA. Review generated candidates before adoption. Save / Apply to Node, Export image and Export project are separate operations.

部分編集を生成したら、**履歴**の候補か採用済みレイヤーの**プロパティ**から**境界を調整**を開けます。ぼかし幅と色合わせを比較し、**合成を適用**を押すと同じ生成結果で合成し直せます。色合わせは境界付近、ぼかしも選択範囲の内側にかかります。旧候補は保存済みのマスクにぼかしを追加できます。

After generating a selection edit, open **Adjust boundary** from the candidate in **History** or its adopted layer in **Properties**. Compare the feather and boundary color match, then choose **Apply blend** to reuse the same generation. Both adjustments stay inside the original selection. Older candidates support additional feathering on their saved masks.

### プロンプト補助 / Prompt enhancer

**P-H3 Imageでは `p-h3-image_prompt_upsampler_w4a8.safetensors` を推奨します。** 同じファイルをMiniMax-H3-Imageでも使えます。ファイルを `ComfyUI/models/text_encoders/` に置き、**設定 → 画像モデル → プロンプト補助（任意）** で選択します。[Pruna AIの配布ページ](https://huggingface.co/PrunaAI/P-H3-Image-Comfy#prompt-upsampler)

MiniMax-H3-Imageでは `qwen3.5_9b_w4a8_gptq.safetensors` も選べます。同じ入力で両方から補助文を取得でき、ローカルの比較では処理時間の順序が測定回によって変わりました。まずは導入済みの方を使い、待ち時間や補助文の内容を見て選んでください。

**Recommended for P-H3 Image:** `p-h3-image_prompt_upsampler_w4a8.safetensors`. MiniMax-H3-Image can use the same file or `qwen3.5_9b_w4a8_gptq.safetensors`. Put the file in `ComfyUI/models/text_encoders/` and select it under **Settings → Image models → Prompt enhancer (optional)**. Both enhancers returned usable prompts for the same selection edit, and their relative speed varied across local runs.

### キャンバスを広げて生成 / Expand canvas with AI

<p>
  <img src="docs/images/expand-canvas-panel.png" alt="上下と右に余白を追加したアウトペイントの操作画面" width="300">
  <img src="docs/images/expand-canvas-result.webp" alt="上と右に店内を、下に人物と床を描き足した結果" width="241">
</p>

**生成 → キャンバスを広げて生成** を開き、枠の辺や角をドラッグするか、上下左右に追加する幅をピクセルで入力します。指示欄は空欄のままでも元の風景の続きを生成できます。**プレビューを生成**で仕上がりを確認してから、**決定**で描き足し部分を別レイヤーに追加します。

Open **Generate → Expand canvas with AI**. Drag an edge or corner, or enter the margins in pixels. Leave the prompt blank to continue the scene. Choose **Generate preview**, then **Apply extension** to add the new area as a separate layer and keep the original image intact.

作例では元の880 × 1184 pxの画像を右310、上191、下203 px広げ、1190 × 1578 pxにしています。

**アウトペイント用LoRA（任意）**　MiniMax-H3-Image用の1500ステップ版は `minimax-h3-image-outpaint.safetensors` です。`ComfyUI/models/loras/` またはそのサブフォルダーに置き、上の画面の［アウトペイント用LoRA］で選んでください。作者の推奨は強度 **1.0**、生成解像度は約4 MPです。［なし］でも生成でき、ファイルと強度は作品内で生成モデルごとに記憶します。[作者の配布ページ・使い方（AusBoss）](https://huggingface.co/ausboss/MiniMax-H3-Image-Outpaint-LoRA)

For the optional MiniMax-H3-Image outpaint LoRA, download the 1500-step file above into `ComfyUI/models/loras/`, then select it under **Outpaint LoRA (optional)**. Start with strength **1.0**. Choose **None** to generate without it.

### 背景削除 / Remove background

<img src="docs/images/remove-background.webp" alt="InSPyReNetで背景を取り除いた前後のプレビュー" width="710">

画像レイヤーを選び、左の **背景削除** を開きます。初回は **ローカルInSPyReNet** が選ばれ、次回は前に選んだ方式を表示します。**プレビューを更新** を押し、背景が透過した結果を確認して **新しいレイヤーとして適用** を選びます。必要に応じて、画像上をクリックして除去・復元する領域を追加し、輪郭の色やぼかしを調整できます。

Select an image layer and open **Remove background**. InSPyReNet is selected on first use, and the dialog remembers the last method. Choose **Update preview** to compare the original with the transparent result, then **Apply as a new layer**. Click the preview to refine removal or restoration regions and adjust the edges as needed.

初回の **プレビューを更新** で、不足しているものと容量の目安が表示されます。確認すると、ComfyUI の Python に CPU 用 ONNX Runtime をセットアップし、選択したモデルを取得します。導入済みのものは再利用します。

On the first **Update preview**, the dialog lists the missing components and their approximate download sizes. Confirm to install CPU ONNX Runtime in ComfyUI’s Python environment and download the selected model. Installed components are reused.

## v0.9.4でできること

| 操作 | 内容 |
|---|---|
| 生成 | 新規・画像全体・選択範囲を自動判定。手動指定も可能。通常のComfyUIキューを利用し、共通バーでステップ/進捗率と対象ジョブの停止を表示 |
| アウトペイント | 上下左右へ拡張し、プレビューから描き足しを別レイヤーに採用。対応するアウトペイント用LoRAは任意 |
| 作業の継続 | 生成中も編集可能。履歴は手動で開き、候補更新でフォーカスを移動しません。採用は新規レイヤーとして追加し、編集中の文字やレイヤーを保持 |
| 文字・吹き出し | 縦横書き、ローカルフォントの書体別選択、自動枠調整、字間/縦横比、線幅、色、集中線、フレーム |
| AI効果文字 | 初期はT2I・参照OFF。ポップ/キュート/ファンシー、縦横、色/グラデーション。生成済み文字へ空の吹き出しを生成・合成し、文字を描き直さない方式 |
| スタンプ | 記号・図形・ハート・音符・動線・レアリティ等を含む110点。文字型SFXは一覧から外し、旧作品用の素材は保持 |
| 選択 | 投げ縄・AIブラシ・矩形・楕円・自動選択・色から選択・選択ブラシ。追加/除外/共通部分、点線の境界表示。選択編集時の背景色ズレを軽減 |
| キャンバス背景 | 最下段の背景を表示切替。透過・単色・グラデーション・網点・平行線・市松 |
| 調整・描画 | 選択プロパティから色相/彩度、明るさ/コントラスト、RGB/各色カーブ、塗り、透明化、コピー、部分生成、効果文字配置。元データ付き調整と透明ペイントをレイヤーとして保持 |
| 漫画仕上げ | CPU漫画フィルター、P-H3漫画フィルター。元画像を保持し、白地・トーン・線画/ベタ・白抜きの4レイヤーへ分離 |
| 背景削除 | InSPyReNet・ISNet・色指定・選択範囲に対応。初回はInSPyReNetを選択し、以後は前回の方式を記憶します。［プレビューを更新］で必要なセットアップを確認し、結果を透過レイヤーに適用できます。CPUで動作し、初回に取得したモデルを再利用します（ISNet 約179 MB、InSPyReNet 約395 MB）。 |
| UI | 分離できるプロパティ/レイヤー/履歴、コンパクトな新規/復元画面、4色の重要操作、共有スウォッチ。表示回転は上部操作バーとRキー |

[現行の操作ガイド](docs/USAGE.md) / [リリース内容](docs/releases/v0.9.4.md) / [変更履歴](CHANGELOG.md)

## 保存・書き出し

- メイン上部の**自動保存**で、生成候補をWebP・既定品質80として保存できます。Save Imageノードの接続は不要です。WebPを保存できなかった場合は、生成候補を保持し、生成パネルと履歴に警告を表示します。
- 保存先は設定の先頭でフォルダー選択。ComfyUIサーバーPC上のフォルダーを選び、未指定なら標準outputを使います。プロジェクトには保存先IDだけを保持するため、別PCでは選び直してください。［設定］の［適用］で保存先などを同じブラウザーに記憶し、エディターの再オープンや新規作品でも使えます。作品自体の変更は［保存・ノードへ適用］で保存します。
- PNG/WebP/JPEGの合成書出しと、再編集用`.ph3tool`を利用できます。透過を保持する場合はPNGまたはWebPを使います。JPEGにはアルファがありません。
- 外側のSave Imageは、エディターでノードへ反映後に外側ワークフローを実行した場合の保存です。エディター内生成の自動保存とは別です。
- 未保存の下書きがあると「新規で開く」「編集を再開」を表示します。新規でも前の下書きを削除しません。

Auto-save stores completed generation candidates as WebP (default quality 80) without an outer Save Image node. Select a server-local output folder at the top of Settings. Export the composition separately as PNG/WebP/JPEG, or retain editable layers/assets in a `.ph3tool` project. Use PNG/WebP for transparency.

## 検証と範囲

- 未保存の編集があるときは、終了時に「保存して閉じる」「保存せず閉じる」「キャンセル」を選べます。テスト用Chromiumで[終了時の保存確認7項目](docs/verification/close-choices/close-choices.json)と[エディター回帰15項目](docs/verification/close-choices/editor-smoke.json)を確認し、Nodeテスト210件が成功しました。
- main反映: [ボタンの使用条件とマスクの説明](docs/COMMAND_AVAILABILITY_JA.md) / [選択部分のコピー・貼り付け](docs/PIXEL_CLIPBOARD_JA.md)。使えない操作を理由付きで無効化し、切り抜き済み画像へのマスク再適用が不要なことを説明しています。Node210件、隔離Chromium31項目で確認。
- main反映: [ce59e89レビュー4件への対応](docs/REVIEW_CE59E89_FIXES_JA.md)。保存後の編集、バックアップ上限、閉じた加工画面からの遅延適用、ブラウザテストの読込を修正しています。
- v0.9.0公開後の修正（main）: [v0.9.0監査5件の修正・回帰検証](docs/AUDIT_FIXES_JA.md)。品質1〜100の保存互換性、加工・ペイントの整合、対象レイヤーだけのプレビュー、外部削除ジョブの終了を修正。新規/サイズ変更は最大2048×2048、旧作品の読込・保存互換性は維持しています。
- リリース時のPython/JavaScriptテストとZIP照合は[リリース記録](docs/releases/v0.9.4.md)を参照してください。
- [2026-11-09の実Chrome/P-H3検証](docs/PRESERVED_LETTERING_VALIDATION_JA.md)では横書き/縦書きの文字保持と透過PNGを確認しています。**これは以前の検証で、v0.9.0全体の新しい実GPU/実画面確認を意味しません。** 最新の編集操作は上記の隔離Chromium試験で確認していますが、稼働中ComfyUIでの全操作や新しいGPU推論を確認したものではありません。
- 任意の第三者画像生成では文字の保持を保証しません。空の吹き出しと既存文字を合成する処理は、元文字をAIへ描き直させません。
- 信頼できる単一利用者のローカルComfyUI向けです。独立した認証/複数利用者の分離はありません。
- PSD、旧`.sbeproj`、4コマ/複数ページ編集は未対応です。**4コマ対応は今後の検討事項であり、仕様・時期は未確定です。**

Historical Chrome/GPU results are linked above. Current CPU/Node regression tests do not certify every latest UI interaction, live ComfyUI startup or new GPU inference. This is a trusted single-user local editor. Four-panel comic/page editing remains an idea, with no committed scope or schedule.

## ライセンス・開発

MIT。元アプリおよびMangaScreen参照部分の出典・ライセンスは[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)と[MANGASCREEN_LICENSE.txt](MANGASCREEN_LICENSE.txt)を参照。第三者フォント/モデル重みは同梱しません。

```sh
node --test tests/*.test.mjs
python -m unittest discover -s tests -p 'test_*.py'
python tools/release_package.py --check
```

テストにはPillow、NumPy、aiohttp、OpenCV、CPU版PyTorchを使用します。追加の開発用依存は利用者のComfyUIへ自動導入しません。過去の段階別資料は`docs/`に保持しています。[公開手順](docs/PUBLISH.md)
