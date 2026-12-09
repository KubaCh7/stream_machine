package pl.streamdeck.deck;

import android.Manifest;
import android.app.Activity;
import android.content.pm.PackageManager;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.view.DisplayCutout;
import android.view.WindowInsets;
import android.window.OnBackInvokedCallback;
import android.window.OnBackInvokedDispatcher;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.graphics.Color;
import android.os.Bundle;
import android.os.Handler;
import android.view.View;
import android.view.WindowManager;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/**
 * Stream deck: pelnoekranowy WebView na http://localhost:8080
 * (komputer udostepnia port przez kabel: adb reverse tcp:8080 tcp:8080).
 */
public class MainActivity extends Activity {
    private static final String URL = "http://localhost:8080/";
    private static final String OFFLINE =
        "<html><head><meta name='viewport' content='width=device-width'></head>"
        + "<body style='margin:0;height:100vh;display:flex;align-items:center;justify-content:center;"
        + "background:#0b0d12;color:#e5e7eb;font:18px sans-serif;text-align:center;line-height:1.5'><div>"
        + "Brak po&#322;&#261;czenia z komputerem.<br>W&#322;&#261;cz deck na komputerze i sprawd&#378; kabel.<br>"
        + "<small style='opacity:.6'>Pr&oacute;buj&#281; sam co 3 s</small><br>"
        + "<button onclick=\"this.textContent='&#321;&#261;cz&#281;...';this.disabled=true;location.href='deck://retry'\" style='margin-top:18px;padding:12px 26px;border:0;"
        + "border-radius:999px;background:#e5e7eb;color:#0b0d12;font:600 17px sans-serif'>Pon&oacute;w pr&oacute;b&#281;</button>"
        + "<br><small style='opacity:.45;font-size:13px'>%ERR%</small>"
        + "</div></body></html>";

    private WebView web;
    private PermissionRequest pending;   // prosba strony o kamere (gesty), czeka na zgode Androida
    private final Handler handler = new Handler();
    private Runnable retry;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        retry = new Runnable() { @Override public void run() { web.loadUrl(URL); } };
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor("#0b0d12"));
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setCacheMode(WebSettings.LOAD_NO_CACHE);
        s.setMediaPlaybackRequiresUserGesture(false);

        // Gesty z kamery: strona prosi o kamere -> Android pyta o zgode (raz) -> kamera dla strony z komputera
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(final PermissionRequest req) {
                runOnUiThread(new Runnable() { @Override public void run() {
                    boolean cam = false;
                    for (String r : req.getResources()) if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(r)) cam = true;
                    if (!cam || !ours(req.getOrigin())) { req.deny(); return; }
                    if (Build.VERSION.SDK_INT < 23 || checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
                        req.grant(new String[] { PermissionRequest.RESOURCE_VIDEO_CAPTURE });
                    } else {
                        pending = req;
                        requestPermissions(new String[] { Manifest.permission.CAMERA }, 1);
                    }
                } });
            }
        });

        web.setWebViewClient(new WebViewClient() {
            // W apce zostaje tylko deck z komputera; kazdy inny adres otwiera sie w przegladarce telefonu
            @Override
            @SuppressWarnings("deprecation")
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                Uri u = Uri.parse(url);
                if (ours(u)) return false;
                if ("deck".equals(u.getScheme()) && "claude-app".equals(u.getHost())) { openClaudeApp(); return true; }
                if ("deck".equals(u.getScheme()) && "retry".equals(u.getHost())) { handler.removeCallbacks(retry); handler.postDelayed(retry, 300); return true; }
                try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (Exception e) { }
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) showOffline(String.valueOf(err.getDescription()));
            }

            @Override
            @SuppressWarnings("deprecation")
            public void onReceivedError(WebView view, int code, String desc, String url) {
                showOffline(desc);
            }
        });

        // Android 15+: okno zawsze na caly ekran, wiec odsuwamy strone od dziury na kamere
        if (Build.VERSION.SDK_INT >= 28) {
            web.setOnApplyWindowInsetsListener(new View.OnApplyWindowInsetsListener() {
                @Override public WindowInsets onApplyWindowInsets(View v, WindowInsets ins) {
                    DisplayCutout c = ins.getDisplayCutout();
                    if (c != null) v.setPadding(c.getSafeInsetLeft(), c.getSafeInsetTop(), c.getSafeInsetRight(), c.getSafeInsetBottom());
                    else v.setPadding(0, 0, 0, 0);
                    return ins;
                }
            });
        }
        // Android 13+ (przewidywane cofanie): gest Wstecz nie zamyka decka, tylko przeladowuje strone
        if (Build.VERSION.SDK_INT >= 33) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT,
                new OnBackInvokedCallback() { @Override public void onBackInvoked() { web.loadUrl(URL); } });
        }

        setContentView(web);
        web.loadUrl(URL);
    }

    // Podglad Claude na decku -> aplikacja Claude na telefonie (albo jej strona w Sklepie Play)
    private void openClaudeApp() {
        Intent i = getPackageManager().getLaunchIntentForPackage("com.anthropic.claude");
        if (i == null) i = new Intent(Intent.ACTION_VIEW, Uri.parse("market://details?id=com.anthropic.claude"));
        try { startActivity(i); } catch (Exception e) {
            try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse("https://play.google.com/store/apps/details?id=com.anthropic.claude"))); } catch (Exception e2) { }
        }
    }

    // Tylko http://localhost:8080 i http://127.0.0.1:8080 (nie np. localhost.zla-strona.pl)
    private static boolean ours(Uri u) {
        if (u == null || !"http".equals(u.getScheme()) || u.getPort() != 8080) return false;
        String h = u.getHost();
        return "localhost".equals(h) || "127.0.0.1".equals(h);
    }

    private void showOffline(String why) {
        String w = why == null ? "" : why.replaceAll("[^A-Za-z0-9_:. -]", "");
        web.loadDataWithBaseURL(null, OFFLINE.replace("%ERR%", w), "text/html", "utf-8", null);
        handler.removeCallbacks(retry);
        handler.postDelayed(retry, 3000);
    }

    @Override
    protected void onResume() {
        super.onResume();
        hideBars();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) hideBars();
    }

    @SuppressWarnings("deprecation")
    private void hideBars() {
        getWindow().getDecorView().setSystemUiVisibility(
            View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
            | View.SYSTEM_UI_FLAG_FULLSCREEN
            | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
            | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
            | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
            | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN);
    }

    @Override
    public void onBackPressed() {
        // Wstecz nie zamyka decka przypadkiem; przeladowuje strone.
        web.loadUrl(URL);
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] res) {
        if (pending == null) return;
        if (res.length > 0 && res[0] == PackageManager.PERMISSION_GRANTED) pending.grant(new String[] { PermissionRequest.RESOURCE_VIDEO_CAPTURE });
        else pending.deny();
        pending = null;
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacks(retry);
        web.destroy();
        super.onDestroy();
    }
}
