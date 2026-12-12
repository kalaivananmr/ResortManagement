package com.lakshmiresort.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.Toast;
import android.content.ContentValues;
import android.os.Build;
import android.os.Environment;
import android.print.PrintAttributes;
import android.print.PrintManager;
import android.provider.MediaStore;
import android.util.Base64;

import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;

/**
 * Lakshmi Resort mobile app (owner and front desk; change request of 10 Dec 2026).
 *
 * The app shows the resort's web portal full screen. Instead of a sign-in page, the portal asks the app for its app
 * key (window.LakshmiApp.key()) and sends it with every request; the server decides what this app may see and do.
 * The key is given only to pages of the resort's own server address. Links to other places (WhatsApp, UPI apps,
 * the phone dialer) open in their own apps.
 */
public class MainActivity extends Activity {
    private static final int FILE_REQUEST = 1;
    private static final String PREFS = "lakshmi";
    private static final String SERVER = "server";

    private WebView web;
    private SharedPreferences prefs;
    private ValueCallback<Uri[]> fileCallback;
    private volatile String server = "";          // e.g. https://resort.example.in
    private volatile String pageOrigin = "";      // origin of the page now showing

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        web = new WebView(this);
        // Android 15+ draws apps edge to edge: keep the page clear of the status bar, the navigation bar and the
        // keyboard. (A WebView ignores its own padding, so it sits in a frame that is padded.)
        android.widget.FrameLayout frame = new android.widget.FrameLayout(this);
        frame.addView(web);
        setContentView(frame);
        if (Build.VERSION.SDK_INT >= 30) frame.setOnApplyWindowInsetsListener((v, insets) -> {
            android.graphics.Insets bars = insets.getInsets(android.view.WindowInsets.Type.systemBars()
                    | android.view.WindowInsets.Type.ime());
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return insets;
        });
        if (Build.VERSION.SDK_INT >= 30) {                     // dark status bar icons on the light page
            int light = android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                    | android.view.WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
            getWindow().getDecorView().post(() -> {
                android.view.WindowInsetsController c = getWindow().getInsetsController();
                if (c != null) c.setSystemBarsAppearance(light, light);
            });
        }
        setUp(web);
        String saved = prefs.getString(SERVER, BuildConfig.SERVER_URL);
        if (BuildConfig.APP_KEY.isEmpty()) {
            new AlertDialog.Builder(this).setTitle(R.string.app_name)
                    .setMessage("This copy of the app was built without its app key. Build it again with mobile/build-apks.ps1.")
                    .setCancelable(false).show();
        } else if (saved == null || saved.isEmpty()) {
            askServer(null);
        } else if (state != null) {
            server = saved;
            web.restoreState(state);
        } else {
            open(saved);
        }
    }

    private void setUp(WebView w) {
        WebSettings s = w.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMediaPlaybackRequiresUserGesture(true);
        s.setUserAgentString(s.getUserAgentString() + " LakshmiResortApp/" + BuildConfig.APP_TYPE);
        CookieManager.getInstance().setAcceptCookie(true);
        w.addJavascriptInterface(new Bridge(), "LakshmiApp");
        w.setWebViewClient(new Client());
        w.setWebChromeClient(new Chrome());
    }

    private void open(String url) {
        server = origin(url);
        prefs.edit().putString(SERVER, server).apply();
        web.loadUrl(server + "/");
    }

    /** "https://host:port" of a web address ("" if it is not one). */
    private static String origin(String url) {
        Uri u = Uri.parse(url.trim());
        if (u.getScheme() == null || u.getHost() == null) return "";
        String o = u.getScheme().toLowerCase() + "://" + u.getHost().toLowerCase();
        return u.getPort() > 0 ? o + ":" + u.getPort() : o;
    }

    private void askServer(String problem) {
        final EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        input.setHint("https://your-resort-address");
        input.setText(server.isEmpty() ? BuildConfig.SERVER_URL : server);
        new AlertDialog.Builder(this)
                .setTitle("Resort server address")
                .setMessage(problem != null ? problem : "Enter the address of the resort's booking system.")
                .setView(input)
                .setCancelable(false)
                .setPositiveButton("Open", (d, i) -> {
                    String o = origin(input.getText().toString());
                    if (o.isEmpty()) askServer("That is not a web address. Example: https://booking.lakshmiresort.in");
                    else open(o);
                })
                .show();
    }

    /** Called by the portal. The key is given only to the resort's own pages. */
    private class Bridge {
        @JavascriptInterface
        public String key() {
            return !server.isEmpty() && server.equals(pageOrigin) ? BuildConfig.APP_KEY : "";
        }

        @JavascriptInterface
        public String appType() {
            return BuildConfig.APP_TYPE;
        }

        @JavascriptInterface
        public String version() {
            return BuildConfig.VERSION_NAME;
        }

        /** The bill or receipt on screen: print it, or "Save as PDF" and send the PDF on WhatsApp. */
        @JavascriptInterface
        public void print(String title) {
            runOnUiThread(() -> {
                String name = title == null || title.isEmpty() ? "Lakshmi Resort" : title;
                PrintManager pm = (PrintManager) getSystemService(PRINT_SERVICE);
                pm.print(name, web.createPrintDocumentAdapter(name), new PrintAttributes.Builder().build());
            });
        }

        /** A download made by the page (for example the year's accounts as CSV): saved to Downloads. */
        @JavascriptInterface
        public void saveFile(String name, String mime, String base64) {
            if (!server.equals(pageOrigin)) return;
            String safe = name.replaceAll("[^A-Za-z0-9._-]", "_");
            try {
                byte[] data = Base64.decode(base64, Base64.DEFAULT);
                if (Build.VERSION.SDK_INT >= 29) {
                    ContentValues v = new ContentValues();
                    v.put(MediaStore.Downloads.DISPLAY_NAME, safe);
                    v.put(MediaStore.Downloads.MIME_TYPE, mime);
                    Uri uri = getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
                    try (OutputStream out = getContentResolver().openOutputStream(uri)) { out.write(data); }
                } else {
                    File dir = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
                    try (OutputStream out = new FileOutputStream(new File(dir, safe))) { out.write(data); }
                }
                runOnUiThread(() -> Toast.makeText(MainActivity.this, "Saved to Downloads: " + safe, Toast.LENGTH_LONG).show());
            } catch (Exception e) {
                runOnUiThread(() -> Toast.makeText(MainActivity.this, "Could not save the file: " + e.getMessage(), Toast.LENGTH_LONG).show());
            }
        }
    }

    private class Client extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            Uri uri = request.getUrl();
            String scheme = uri.getScheme() == null ? "" : uri.getScheme();
            if ((scheme.equals("http") || scheme.equals("https")) && origin(uri.toString()).equals(server)) {
                return false;                                   // the resort's own pages stay in the app
            }
            try {                                               // WhatsApp, UPI apps, dialer, maps, other sites
                startActivity(new Intent(Intent.ACTION_VIEW, uri));
            } catch (ActivityNotFoundException e) {
                Toast.makeText(MainActivity.this, "No app on this phone can open this link", Toast.LENGTH_LONG).show();
            }
            return true;
        }

        @Override
        public void onPageStarted(WebView view, String url, Bitmap favicon) {
            pageOrigin = origin(url);
        }

        @Override
        public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
            if (!request.isForMainFrame()) return;
            new AlertDialog.Builder(MainActivity.this)
                    .setTitle("Cannot reach the resort server")
                    .setMessage(server + "\n\n" + error.getDescription()
                            + "\n\nCheck the internet connection, then try again.")
                    .setCancelable(false)
                    .setPositiveButton("Try again", (d, i) -> web.reload())
                    .setNegativeButton("Change address", (d, i) -> askServer(null))
                    .show();
        }
    }

    /** Photo of a guest's ID at check-in, bills for expenses: the camera or the gallery. */
    private class Chrome extends WebChromeClient {
        @Override
        public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
            if (fileCallback != null) fileCallback.onReceiveValue(null);
            fileCallback = callback;
            try {
                startActivityForResult(params.createIntent(), FILE_REQUEST);
            } catch (ActivityNotFoundException e) {
                fileCallback = null;
                return false;
            }
            return true;
        }
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        if (request == FILE_REQUEST && fileCallback != null) {
            fileCallback.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data));
            fileCallback = null;
            return;
        }
        super.onActivityResult(request, result, data);
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    protected void onDestroy() {
        web.setVisibility(View.GONE);
        web.destroy();
        super.onDestroy();
    }
}
