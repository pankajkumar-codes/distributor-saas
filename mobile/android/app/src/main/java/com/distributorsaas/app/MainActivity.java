package com.distributorsaas.app;

import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.CookieManager;
import androidx.activity.EdgeToEdge;
import com.getcapacitor.BridgeActivity;

/**
 * The whole app is the web app in Capacitor's WebView. This class only adds what a WebView lacks by default.
 */
public class MainActivity extends BridgeActivity {

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        EdgeToEdge.enable(this);
        // The page is served as https://<webHost> and the API is https://api.<domain>: the same site, so its
        // SameSite=Strict refresh cookie is first-party. Say so explicitly, so a WebView that counts by host rather
        // than by site still keeps the sign-in.
        CookieManager.getInstance().setAcceptThirdPartyCookies(bridge.getWebView(), true);
        // A WebView ignores downloads unless told what to do with them. The web app's downloads (invoice PDFs,
        // GSTR-1 files, exports) are short-lived signed https links, so hand them to the phone's browser, which
        // saves the file. Only https links leave the app; anything else is ignored.
        bridge.getWebView().setDownloadListener((url, userAgent, contentDisposition, mimeType, contentLength) -> {
            Uri uri = Uri.parse(url);
            if (!"https".equalsIgnoreCase(uri.getScheme())) return;
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, uri).addCategory(Intent.CATEGORY_BROWSABLE));
            } catch (ActivityNotFoundException ignored) {
                // no browser on the phone: nothing to hand the file to
            }
        });
    }
}
